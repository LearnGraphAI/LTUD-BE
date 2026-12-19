"""Generate and grade quizzes without keeping database transactions open over HTTP."""

from datetime import datetime
from functools import wraps
from uuid import uuid4

from marshmallow import ValidationError

from app.extensions import db
from app.models.learning import ConceptNode, DiagnosticQuestion, QuizAttempt, Subject
from app.repositories import diagnostic_repository as repo
from app.repositories.graph_repository import GraphRepository
from app.schemas.diagnostic_schema import (
    Evaluation, GeneratedQuiz, Mastery, PrivateQuestion, normalized, public_attempt, public_question,
)
from app.services.ai_service import AiService, AiServiceError
from app.services.auth_service import limit_diagnostics
from app.services.graph_errors import GraphServiceError
from app.services.graph_service import update_coverage
from app.services.learning_graph import LearningGraph
from app.utils.datetime_utils import iso_utc, utc_now


def _owned(actor: str, sid: int, lock: bool = False) -> Subject:
    subject = repo.subject(sid, lock)
    if not subject:
        raise GraphServiceError("Subject was not found", "SUBJECT_NOT_FOUND")
    if subject.user_id != actor:
        raise GraphServiceError("Forbidden", "FORBIDDEN")
    return subject


def _validated(schema, data: dict) -> dict:
    try:
        return schema.load(data)
    except ValidationError as exc:
        raise AiServiceError("Invalid diagnostic data from AI service") from exc


def _source(subject: Subject, values: dict) -> tuple[dict, dict]:
    if "scan_id" in values:
        scan = GraphRepository.get_scan(values["scan_id"])
        if not scan or scan.subject_id != subject.id:
            raise GraphServiceError("Scan was not found", "SCAN_NOT_FOUND")
        if scan.status != "COMPLETED":
            raise GraphServiceError("Commit the scan first", "SCAN_NOT_COMPLETED")
    rows = repo.source_nodes(subject.id, values)
    if "node_ids" in values and len(rows) != len(values["node_ids"]):
        raise GraphServiceError("Active concept was not found", "NODE_NOT_FOUND")
    if not rows:
        raise GraphServiceError("No active concepts", "NO_CONCEPTS", {"scan_id": ["No active concepts."]})
    if any(len(r.summary) > 4000 or len(r.formula_latex or "") > 1000 for r in rows):
        raise ValidationError("Each concept allows 4000 summary and 1000 formula characters.", "node_ids")
    if len(rows) > 50 or sum(len(r.summary) + len(r.formula_latex or "") for r in rows) > 60000:
        raise ValidationError("Select fewer nodes to fit the diagnostic input limit.", "node_ids")
    nodes = [{"canonical_key": r.canonical_key, "title": r.title, "summary": r.summary,
              "formula_latex": r.formula_latex} for r in rows]
    return ({"subject_name": subject.name, "nodes": nodes, "question_count": values["question_count"],
             "question_types": values["question_types"]}, {r.canonical_key: r.id for r in rows})


def _new_question(data: dict, node_id: int, quiz_id: str, now: datetime,
                  parent_id: int | None = None) -> DiagnosticQuestion:
    fields = {k: v for k, v in data.items() if k != "canonical_key"}
    return DiagnosticQuestion(**fields, node_id=node_id, quiz_id=quiz_id, created_at=now, parent_question_id=parent_id)


def _rollback_on_error(operation):
    @wraps(operation)
    def run(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except Exception:
            db.session.rollback()
            raise
    return run


def draft_quiz(actor: str, payload: dict, ids: dict, config: dict) -> list[dict]:
    """Generate a validated quiz before obtaining any write locks."""
    limit_diagnostics(actor, "quiz", config["DIAGNOSTIC_QUIZZES_PER_HOUR"])
    result = AiService.generate_quiz(config, payload)
    items = _validated(GeneratedQuiz(), result)["questions"]
    keys = {q["canonical_key"] for q in items}
    if (len(items) != payload["question_count"] or not keys <= ids.keys()
            or len(keys) != min(len(ids), len(items))
            or {q["question_type"] for q in items} != set(payload["question_types"])
            or len({normalized(q["question_text"]) for q in items}) != len(items)):
        raise AiServiceError("Unexpected quiz scope or question count")
    return items


def save_quiz(items: list[dict], ids: dict) -> dict:
    """Flush all questions in the caller's transaction after rechecking the source."""
    quiz_id, now = uuid4().hex, utc_now()
    questions = [_new_question(q, ids[q["canonical_key"]], quiz_id, now) for q in items]
    repo.save(questions)
    return _quiz_data(quiz_id, [(q, False, None) for q in questions])


@_rollback_on_error
def generate(actor: str, sid: int, values: dict, config: dict) -> dict:
    payload, ids = _source(_owned(actor, sid), values)
    items = draft_quiz(actor, payload, ids, config)
    if _source(_owned(actor, sid, lock=True), values) != (payload, ids):
        raise GraphServiceError("Quiz source changed. Retry generation.", "DIAGNOSTIC_CHANGED")
    response = save_quiz(items, ids)
    db.session.commit()
    return response


def _quiz_data(quiz_id: str, rows: list) -> dict:
    return {"quiz_id": quiz_id, "created_at": iso_utc(rows[0][0].created_at),
            "questions": [{**public_question(q, archived), "attempt": public_attempt(a) if a else None}
                          for q, archived, a in rows]}


def detail(actor: str, sid: int, quiz_id: str) -> dict:
    _owned(actor, sid)
    rows = repo.quiz(sid, quiz_id)
    if not rows:
        raise GraphServiceError("Quiz was not found", "QUIZ_NOT_FOUND")
    return _quiz_data(quiz_id, [(q, n.is_archived, a) for q, n, a in rows])


def history(actor: str, sid: int, page: int, limit: int) -> tuple[list, dict]:
    _owned(actor, sid)
    rows, total = repo.history(sid, page, limit)
    pages = (total + limit - 1) // limit
    data = [{"quiz_id": row.quiz_id, "created_at": iso_utc(row.created_at), "question_count": row.question_count,
             "answered_count": row.answered_count} for row in rows]
    return data, {"pagination": {"page": page, "limit": limit, "total_items": total, "total_pages": pages,
                                 "has_next": page < pages, "has_previous": page > 1}}


def _submission(sid: int, quiz_id: str, values: dict) -> tuple:
    row = repo.question(sid, quiz_id, values["question_id"])
    if not row:
        raise GraphServiceError("Question was not found", "QUESTION_NOT_FOUND")
    q, node, attempt, child = row
    answer = values["user_answer"].strip()
    if q.question_type == "MCQ":
        answer = answer.upper()
        if answer not in ("A", "B", "C", "D"):
            raise ValidationError("Select A, B, C or D.", "user_answer")
    if attempt and attempt.user_answer != answer:
        raise GraphServiceError("Question already answered", "ALREADY_ANSWERED")
    if not attempt and node.is_archived:
        raise GraphServiceError("Concept is archived", "NODE_ARCHIVED")
    private = PrivateQuestion().dump(q)
    private["canonical_key"] = node.canonical_key
    link = None
    if q.probe_reason and not attempt:
        source = repo.question(sid, quiz_id, q.probe_for_question_id)
        if not source or not source[2] or source[2].is_correct or not source[2].mistake_analysis:
            raise GraphServiceError("The original mistake is unavailable", "DIAGNOSTIC_CHANGED")
        depths = LearningGraph(sid).suspects(source[1].id)
        if node.id not in depths:
            raise GraphServiceError("The prerequisite probe is stale", "DIAGNOSTIC_CHANGED")
        link = source[2], depths
    return node, attempt, child, link, {"question_id": q.id, "question": private, "user_answer": answer}


def _evaluate(config: dict, payload: dict) -> dict:
    result = AiService.evaluate_answer(config, payload)
    grade = _validated(Evaluation(), result)
    item, probe = grade["evidence"], grade["follow_up_question"]
    question = payload["question"]
    mcq = question["question_type"] == "MCQ"
    correct = item["score"] == 100
    if (item["question_id"] != payload["question_id"] or item["canonical_key"] != question["canonical_key"]
            or result["is_correct"] is not correct
            or (mcq and item["score"] != (100 if question["correct_answer"] == payload["user_answer"] else 0))
            or bool(probe) != (not mcq and not correct)):
        raise AiServiceError("Inconsistent answer evaluation")
    if probe and (probe["question_type"] != "SOCRATIC_OPEN" or probe["canonical_key"] != item["canonical_key"]
                  or normalized(probe["question_text"]) == normalized(question["question_text"])):
        raise AiServiceError("Inconsistent follow-up question")
    return grade


def _assess(config: dict, key: str, evidence: list[dict]) -> dict:
    policy = {"fragile_min": config["DIAGNOSTIC_FRAGILE_MIN"], "mastered_min": config["DIAGNOSTIC_MASTERED_MIN"]}
    if not 1 <= policy["fragile_min"] < policy["mastered_min"] <= 100:
        raise GraphServiceError("Invalid diagnostic policy", "SERVICE_UNAVAILABLE")
    result = AiService.assess_mastery(config, {"policy": policy, "canonical_keys": [key], "evidence": evidence})
    assessment, = _validated(Mastery(), result)["assessments"]
    count = len(evidence)
    score = (sum(item["score"] for item in evidence) + count // 2) // count
    status = "GAP"
    if score >= policy["mastered_min"]:
        status = "MASTERED"
    elif score >= policy["fragile_min"]:
        status = "FRAGILE"
    if assessment != {"canonical_key": key, "evaluated_count": count, "assessment_score": score,
                      "suggested_status": status}:
        raise AiServiceError("Inconsistent mastery assessment")
    return assessment


def _answer_data(subject: Subject, node: ConceptNode, attempt: QuizAttempt, child: DiagnosticQuestion | None) -> dict:
    return {"attempt": public_attempt(attempt),
            "follow_up_question": public_question(child, node.is_archived) if child else None,
            "node_id": node.id, "mastery_status": node.mastery_status, "mastery_score": node.mastery_score,
            "coverage_percent": subject.coverage_percent}


@_rollback_on_error
def submit(actor: str, sid: int, quiz_id: str, values: dict, config: dict) -> tuple[dict, bool]:
    subject = _owned(actor, sid)
    node, attempt, child, link, payload = _submission(sid, quiz_id, values)
    if attempt:
        return _answer_data(subject, node, attempt, child), False
    node_id, key = node.id, node.canonical_key
    origin_id = link[0].id if link else None
    prior = repo.prior_evidence(node_id, key)
    limit_diagnostics(actor, "answer", config["DIAGNOSTIC_ANSWERS_PER_HOUR"])
    grade = _evaluate(config, payload)
    assessment = _assess(config, key, [*prior, grade["evidence"]])

    # Serialize with graph commits, deletions and other submissions after both network calls.
    subject = _owned(actor, sid, lock=True)
    node, attempt, child, link, current = _submission(sid, quiz_id, values)
    if attempt:
        response = _answer_data(subject, node, attempt, child)
        db.session.rollback()
        return response, False
    if (current != payload or node.id != node_id or repo.prior_evidence(node_id, key) != prior
            or (link[0].id if link else None) != origin_id):
        raise GraphServiceError("Evidence changed. Retry submission.", "DIAGNOSTIC_CHANGED")

    now = utc_now()
    attempt = QuizAttempt(node_id=node_id, question_id=payload["question_id"], user_answer=payload["user_answer"],
                          is_correct=grade["is_correct"], score=grade["evidence"]["score"],
                          ai_feedback=grade["ai_feedback"], timestamp=now)
    if grade["follow_up_question"]:
        child = _new_question(grade["follow_up_question"], node_id, quiz_id, now, attempt.question_id)
    node.mastery_score = assessment["assessment_score"]
    node.mastery_status = assessment["suggested_status"]
    node.last_reviewed_at = now
    repo.save([attempt, child] if child else [attempt])
    if link and attempt.score == 0:
        # Prefer the deepest verified prerequisite regardless of probe submission order.
        origin, depths = link
        previous = origin.root_cause_node_id
        if previous not in depths or (depths[node_id], -node_id) > (depths[previous], -previous):
            origin.root_cause_node_id = node_id
    update_coverage(subject, *repo.coverage_counts(sid))
    response = _answer_data(subject, node, attempt, child)
    db.session.commit()
    return response, True
