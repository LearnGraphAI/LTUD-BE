"""Fixed practice questions. Serialize changes on the owning subject, never across AI calls."""

from app.extensions import db
from app.models.learning import Quiz, QuizSession
from app.repositories import diagnostic_repository as diagnostics, quiz_repository as repo
from app.repositories.graph_repository import GraphRepository
from app.schemas.diagnostic_schema import public_attempt, public_question
from app.services import diagnostic_service as diagnostic
from app.services.graph_errors import GraphServiceError
from app.services.learning_graph import LearningGraph
from app.utils.datetime_utils import iso_utc, utc_now


def _source(subject, values: dict) -> tuple[dict, dict, str]:
    sid, mode = subject.id, values["source_type"]
    count = values["question_count"]
    payload = {"subject_name": subject.name, "question_count": count, "require_standalone": True,
               "difficulty": values["difficulty"], "question_types": values["question_types"]}
    title = subject.name
    ids = values.get("node_ids")
    if mode == "DOCUMENT":
        scan = GraphRepository.get_scan(values["scan_id"])
        if not scan or scan.subject_id != sid:
            raise GraphServiceError("Scan was not found", "SCAN_NOT_FOUND")
        if scan.status != "COMPLETED":
            raise GraphServiceError("Commit the scan first", "SCAN_NOT_COMPLETED")
        title = scan.title
        markdown = (scan.extracted_markdown or "").strip()
        if markdown:
            # Sample across long documents instead of silently using only the first chapter.
            if len(markdown) > 30000:
                offsets = [(len(markdown) - 2900) * i // 9 for i in range(10)]
                markdown = "\n[…]\n".join(markdown[i:i+2900] for i in offsets)
            payload["extracted_markdown"] = markdown
    elif mode == "KNOWLEDGE_GAPS":
        path = LearningGraph(sid).path(diagnostics.confirmed_causes(sid))
        ids = [step["node_id"] for step in path if step["action"] == "REVIEW"][:count]
        title = f"Ôn kiến thức yếu · {subject.name}"
    rows = repo.sources(sid, scan_id=values.get("scan_id"), node_ids=ids)
    if ids is not None and len(rows) != len(ids):
        raise GraphServiceError("Active concept was not found", "NODE_NOT_FOUND")
    if not rows:
        raise GraphServiceError("No active concepts for this selection", "NO_CONCEPTS")
    if mode == "CONCEPT":
        title = ", ".join(r.title for r in rows)
    if len(rows) > count:
        rows = [rows[i * (len(rows)-1) // (count-1)] for i in range(count)]
    payload["nodes"] = [{"canonical_key": r.canonical_key, "title": r.title, "summary": r.summary[:4000],
                         "formula_latex": (r.formula_latex or "")[:1000] or None} for r in rows]
    return payload, {r.canonical_key: r.id for r in rows}, title[:200]


def _quiz(actor: str, sid: int, quiz_id: str, *, lock: bool = False) -> Quiz:
    diagnostic._owned(actor, sid, lock)
    quiz = repo.get(sid, quiz_id)
    if not quiz:
        raise GraphServiceError("Quiz was not found", "QUIZ_NOT_FOUND")
    return quiz


def _info(quiz: Quiz) -> dict:
    return {"quiz_id": quiz.id, "title": quiz.title, "source_type": quiz.source_type,
            "source_config": quiz.source_config, "difficulty": quiz.difficulty,
            "question_count": quiz.question_count, "created_at": iso_utc(quiz.created_at)}


def _score(points: int | None, count: int) -> float | None:
    return None if points is None else round(points / (10 * count), 2)


def _summary(quiz: Quiz, session: QuizSession) -> dict:
    return {"session_id": session.id, "number": session.number,
            "status": "COMPLETED" if session.completed_at else "IN_PROGRESS",
            "started_at": iso_utc(session.started_at), "completed_at": iso_utc(session.completed_at),
            "score": _score(session.points, quiz.question_count)}


def _page(page: int, limit: int, total: int) -> dict:
    pages = (total + limit - 1) // limit
    return {"pagination": {"page": page, "limit": limit, "total_items": total, "total_pages": pages,
                           "has_next": page < pages, "has_previous": page > 1}}


@diagnostic._rollback_on_error
def generate(actor: str, sid: int, values: dict, config: dict) -> dict:
    payload, ids, title = _source(diagnostic._owned(actor, sid), values)
    items = diagnostic.draft_quiz(actor, payload, ids, config)
    if _source(diagnostic._owned(actor, sid, lock=True), values) != (payload, ids, title):
        raise GraphServiceError("Quiz source changed. Retry generation.", "DIAGNOSTIC_CHANGED")
    draft = diagnostic.save_quiz(items, ids)
    quiz = Quiz(id=draft["quiz_id"], subject_id=sid, title=title, source_type=values["source_type"],
                source_config=values, difficulty=values["difficulty"], question_count=len(items), created_at=utc_now())
    diagnostics.save([quiz])
    result = _detail(quiz, None)
    db.session.commit()
    return result


def library(actor: str, sid: int | None, page: int, limit: int, status: str | None = None) -> tuple[list, dict]:
    if sid is not None:
        diagnostic._owned(actor, sid)
    rows, total = repo.library(actor, sid, page, limit, status)
    data = []
    for quiz, session, name, code, best, first, completed, mcq, opened, answered in rows:
        latest = _summary(quiz, session) if session else None
        delta = session.points - first if session and session.points is not None and first is not None else None
        data.append({**_info(quiz), "status": latest["status"] if latest else "NOT_STARTED",
                     "subject_id": quiz.subject_id, "subject_name": name, "subject_code": code,
                     "mcq_count": mcq or 0, "open_count": opened or 0, "completed_session_count": completed or 0,
                     "answered_count": answered, "session_count": session.number if session else 0,
                     "latest_session": latest, "best_score": _score(best, quiz.question_count),
                     "change_from_first": _score(delta, quiz.question_count)})
    return data, _page(page, limit, total)


@diagnostic._rollback_on_error
def edit(actor: str, sid: int, quiz_id: str, title: str | None) -> dict:
    quiz = _quiz(actor, sid, quiz_id, lock=True)
    if title is None:
        quiz.deleted_at = utc_now()
    else:
        quiz.title = title.strip()
    data = _info(quiz)
    db.session.commit()
    return data


def history(actor: str, sid: int, quiz_id: str, page: int, limit: int) -> tuple[list, dict]:
    quiz = _quiz(actor, sid, quiz_id)
    rows, total = repo.sessions(quiz.id, page, limit)
    return [_summary(quiz, session) for session in rows], _page(page, limit, total)


def _detail(quiz: Quiz, session: QuizSession | None) -> dict:
    rows = repo.questions(quiz, session.id if session else None)
    documents = repo.related_documents(quiz, {node.id for _, node, _ in rows})
    questions = []
    totals = {"correct": 0, "partial": 0, "incorrect": 0, "unanswered": 0}
    for q, node, attempt in rows:
        item = {**public_question(q, node.is_archived), "node_title": node.title,
                "source_documents": documents.get(node.id, []),
                "attempt": public_attempt(attempt) if attempt else None}
        if attempt or (session and session.completed_at):
            item.update(correct_answer=q.correct_answer, explanation=q.explanation)
        state = ("unanswered" if not attempt else "correct" if attempt.is_correct
                 else "partial" if attempt.score else "incorrect")
        totals[state] += 1
        questions.append(item)
    # Historical sessions without a recorded count cannot be reconstructed from today's evidence.
    mastery = [{"evidence_count": None, "has_sufficient_evidence": None, **item}
               for item in session.mastery_snapshot] if session else []
    subject = diagnostics.subject(quiz.subject_id)
    return {**_info(quiz), "subject_id": quiz.subject_id, "subject_name": subject.name, "subject_code": subject.code,
            "mcq_count": sum(q.question_type == "MCQ" for q, _, _ in rows),
            "open_count": sum(q.question_type == "SOCRATIC_OPEN" for q, _, _ in rows),
            "session": _summary(quiz, session) if session else None, "questions": questions,
            "totals": totals, "mastery": mastery}


def detail(actor: str, sid: int, quiz_id: str, session_id: int | None = None) -> dict:
    quiz = _quiz(actor, sid, quiz_id)
    session = repo.session(quiz.id, session_id)
    if session_id is not None and not session:
        raise GraphServiceError("Session was not found", "QUIZ_SESSION_NOT_FOUND")
    return _detail(quiz, session)


@diagnostic._rollback_on_error
def start(actor: str, sid: int, quiz_id: str) -> tuple[dict, bool]:
    quiz = _quiz(actor, sid, quiz_id, lock=True)
    prior = repo.session(quiz.id)
    if prior and not prior.completed_at:
        data = _detail(quiz, prior)
        db.session.rollback()
        return data, False
    rows = repo.questions(quiz)
    if len(rows) != quiz.question_count or any(node.is_archived for _, node, _ in rows):
        raise GraphServiceError("Quiz contains unavailable concepts", "NODE_ARCHIVED")
    nodes = {node.id: node for _, node, _ in rows}
    counts = repo.evidence_counts(set(nodes))
    snapshot = [
        {**diagnostic.evidence_summary(counts.get(n.id, 0)), "node_id": n.id, "title": n.title,
         "before": n.mastery_score, "after": n.mastery_score,
         "status_before": n.mastery_status, "status_after": n.mastery_status}
        for n in nodes.values()
    ]
    session = QuizSession(quiz_id=quiz.id, number=prior.number+1 if prior else 1,
                          started_at=utc_now(), mastery_snapshot=snapshot)
    diagnostics.save([session])
    data = _detail(quiz, session)
    db.session.commit()
    return data, True


@diagnostic._rollback_on_error
def complete(actor: str, sid: int, quiz_id: str, session_id: int) -> dict:
    quiz = _quiz(actor, sid, quiz_id, lock=True)
    session = repo.session(quiz.id, session_id)
    if not session:
        raise GraphServiceError("Session was not found", "QUIZ_SESSION_NOT_FOUND")
    if not session.completed_at:
        answers = [a for _, _, a in repo.questions(quiz, session.id) if a]
        if not answers:
            raise GraphServiceError("Answer at least one question first", "QUIZ_EMPTY")
        session.points = sum(a.score for a in answers)
        session.completed_at = utc_now()
    data = _detail(quiz, session)
    db.session.commit()
    return data
