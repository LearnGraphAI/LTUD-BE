"""Generate a lesson snapshot, record recall practice and attach fresh diagnostic quizzes."""

from app.extensions import db
from app.models.learning import StudySession, Subject
from app.repositories import diagnostic_repository as diagnostics, study_repository as repo
from app.schemas.diagnostic_schema import normalized
from app.schemas.study_schema import GeneratedSession, drill_answers, public_session
from app.services import diagnostic_service as quiz
from app.services.ai_service import AiService, AiServiceError
from app.services.auth_service import limit_diagnostics
from app.services.graph_errors import GraphServiceError
from app.services.learning_graph import LearningGraph, allocate_minutes
from app.utils.datetime_utils import iso_utc, utc_now


def lesson_text(step: dict) -> str:
    # Reserve room for worked counterexamples even when the explanation is long.
    examples = [text.strip() for text in step["counter_examples"] if text.strip()]
    cases = "\n\n".join(examples)
    explanation = step["analogy_explanation"].strip()
    if not cases:
        return explanation[:4000]
    cases = cases[:3000]
    intro = explanation[:4000 - len(cases) - 2]
    if len(intro) < len(explanation) and "\n\n" in intro:
        intro = intro.rsplit("\n\n", 1)[0]
    return f"{intro.rstrip()}\n\n{cases}"


def _short(value: str | None) -> str | None:
    if isinstance(value, str):
        return value.strip()[:1000] or None
    return None


def _notes(sid: int, ids: list[int]) -> dict[int, dict]:
    rows = diagnostics.source_nodes(sid, {"node_ids": ids})
    if len(rows) != len(ids):
        raise GraphServiceError("Study targets changed or were archived", "STUDY_SOURCE_CHANGED")
    return {row.id: {"canonical_key": row.canonical_key, "title": row.title, "summary": row.summary[:4000],
                     "formula_latex": _short(row.formula_latex)} for row in rows}


def _snapshot(subject: Subject, duration: int) -> tuple[list[dict], dict]:
    sid = subject.id
    ordered = LearningGraph(sid).path(diagnostics.confirmed_causes(sid))
    steps = allocate_minutes(ordered, duration)["steps"]
    if not steps:
        raise GraphServiceError("No current knowledge gaps. Take a diagnostic quiz first.", "NO_LEARNING_PATH")
    ids = [step["node_id"] for step in steps]
    notes = _notes(sid, ids)
    errors = repo.recent_errors(sid, ids)
    documents = repo.document_context(sid, ids)
    targets = []
    for step in steps:
        key = step["node_id"]
        error = errors.get(key)
        targets.append({
            **notes[key], "minutes": step["minutes"],
            "mastery_score": step["mastery_score"], "mastery_status": step["mastery_status"],
            "is_root_cause": step["is_root_cause"],
            "document_overview": _short(documents.get(key, {}).get("overview")),
            "recent_feedback": _short(error.ai_feedback) if error else None,
            "mistake_analysis": _short(error.mistake_analysis) if error else None,
        })
    return steps, {"subject_name": subject.name, "duration_minutes": duration, "steps": targets}


@quiz._rollback_on_error
def start(actor: str, sid: int, duration: int, config: dict) -> dict:
    steps, payload = _snapshot(quiz._owned(actor, sid), duration)
    limit_diagnostics(actor, "micro-session", config["DIAGNOSTIC_QUIZZES_PER_HOUR"])
    result = AiService.generate_micro_session(config, payload)
    lessons = quiz._validated(GeneratedSession(), result)["lessons"]
    keys = [target["canonical_key"] for target in payload["steps"]]
    if lessons.keys() != set(keys):
        raise AiServiceError("Invalid lesson coverage")
    content, texts = [], set()
    for step, key in zip(steps, keys, strict=True):
        lesson = lessons[key]
        count = 1 + sum(step["minutes"] >= threshold for threshold in (5, 7, 10, 15, 20))
        drills = lesson["active_recall_drills"]
        if len(drills) != count or len(lesson["counter_examples"]) != min(count, 3):
            raise AiServiceError("Lesson depth does not match the plan")
        for drill in drills:
            text = normalized(drill["question_text"])
            if text in texts:
                raise AiServiceError("Repeated recall drill")
            texts.add(text)
        content.append({**step, **lesson, "drill_answers": [None] * count, "completed_at": None})

    if _snapshot(quiz._owned(actor, sid, lock=True), duration) != (steps, payload):
        raise GraphServiceError("Learning path changed. Retry generation.", "STUDY_SOURCE_CHANGED")
    session = StudySession(subject_id=sid, target_node_ids_json=[s["node_id"] for s in steps],
                           duration_minutes=duration, created_at=utc_now(),
                           lesson_content_json={"version": 2, "steps": content, "reassessment_quiz_ids": []})
    diagnostics.save([session])
    response = public_session(session)
    db.session.commit()
    return response


def _owned(actor: str, session_id: int, lock: bool = False) -> tuple[Subject, StudySession]:
    sid = repo.subject_id(session_id)
    if sid is None:
        raise GraphServiceError("Study session was not found", "STUDY_SESSION_NOT_FOUND")
    subject = quiz._owned(actor, sid, lock=lock)
    session = repo.get(sid, session_id)
    if session is None:
        raise GraphServiceError("Study session was not found", "STUDY_SESSION_NOT_FOUND")
    content = session.lesson_content_json
    if not isinstance(content, dict) or content.get("version") not in (1, 2):
        raise GraphServiceError("No resumable lesson in this record", "UNSUPPORTED_STUDY_SESSION")
    return subject, session


def detail(actor: str, session_id: int) -> dict:
    _, session = _owned(actor, session_id)
    return public_session(session)


@quiz._rollback_on_error
def progress(actor: str, session_id: int, index: int, answer: str, drill_index: int = 0) -> dict:
    _, session = _owned(actor, session_id, lock=True)
    content = session.lesson_content_json
    steps = list(content["steps"])
    if index >= len(steps) or any(s["completed_at"] is None for s in steps[:index]):
        raise GraphServiceError("Answer the current step first", "STUDY_STEP_CONFLICT")
    step = steps[index]
    drills = step["active_recall_drills"]
    answers = drill_answers(step)
    if drill_index >= len(drills) or any(answers[i] != drills[i]["correct_answer"] for i in range(drill_index)):
        raise GraphServiceError("Answer the current drill first", "STUDY_STEP_CONFLICT")
    choice = answer.upper()
    if answers[drill_index] != choice:
        correct = drills[drill_index]["correct_answer"]
        if session.is_completed or step["completed_at"] is not None or answers[drill_index] == correct:
            raise GraphServiceError("This drill is already completed", "STUDY_STEP_CONFLICT")
        answers[drill_index] = choice
        passed = drill_index == len(drills) - 1 and choice == correct
        update = {"user_answer": choice} if content["version"] == 1 else {"drill_answers": answers}
        steps[index] = dict(step, **update, completed_at=iso_utc(utc_now()) if passed else None)
        session.lesson_content_json = dict(content, steps=steps)
    response = public_session(session)
    db.session.commit()
    return response


@quiz._rollback_on_error
def complete(actor: str, session_id: int) -> dict:
    _, session = _owned(actor, session_id, lock=True)
    if not session.is_completed:
        if any(step["completed_at"] is None for step in session.lesson_content_json["steps"]):
            raise GraphServiceError("Pass all recall drills first", "STUDY_INCOMPLETE")
        session.is_completed = True
        session.completed_at = utc_now()
    response = public_session(session)
    db.session.commit()
    return response


def _sources(subject: Subject, session: StudySession) -> list[tuple[dict, dict]]:
    # A session can cover ten targets. Each existing diagnostic covers at most five.
    ids = session.target_node_ids_json
    notes = _notes(subject.id, ids)
    batches = []
    for i in range(0, len(ids), 5):
        group = ids[i:i + 5]
        payload = {"subject_name": subject.name, "nodes": [notes[key] for key in group],
                   "question_count": max(3, len(group)), "question_types": ["MCQ", "SOCRATIC_OPEN"]}
        batches.append((payload, {notes[key]["canonical_key"]: key for key in group}))
    return batches


def _saved_quizzes(actor: str, session: StudySession) -> dict:
    ids = session.lesson_content_json["reassessment_quiz_ids"]
    return {"session_id": session.id, "quizzes": [quiz.detail(actor, session.subject_id, qid) for qid in ids]}


@quiz._rollback_on_error
def reassess(actor: str, session_id: int, config: dict) -> tuple[dict, bool]:
    subject, session = _owned(actor, session_id)
    if not session.is_completed:
        raise GraphServiceError("Complete the session before reassessing", "STUDY_INCOMPLETE")
    if session.lesson_content_json["reassessment_quiz_ids"]:
        return _saved_quizzes(actor, session), False

    sources = _sources(subject, session)
    drafts = [quiz.draft_quiz(actor, payload, ids, config) for payload, ids in sources]
    subject, session = _owned(actor, session_id, lock=True)
    if session.lesson_content_json["reassessment_quiz_ids"]:
        response = _saved_quizzes(actor, session)
        db.session.rollback()
        return response, False
    if not session.is_completed or _sources(subject, session) != sources:
        raise GraphServiceError("Study concepts changed. Retry reassessment.", "STUDY_SOURCE_CHANGED")
    quizzes = [quiz.save_quiz(items, ids) for items, (_, ids) in zip(drafts, sources, strict=True)]
    session.lesson_content_json = dict(session.lesson_content_json,
                                       reassessment_quiz_ids=[q["quiz_id"] for q in quizzes])
    db.session.commit()
    return {"session_id": session_id, "quizzes": quizzes}, True
