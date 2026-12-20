"""Analyze persisted mistakes and build current recommendations for the subject owner."""

from app.extensions import db
from app.repositories import diagnostic_repository as repo
from app.schemas.diagnostic_schema import MistakeAnalysis, PrivateQuestion, ProbeBatch, normalized, public_question
from app.services.ai_service import AiService, AiServiceError
from app.services.auth_service import limit_diagnostics
from app.services.diagnostic_service import _new_question, _owned, _rollback_on_error, _validated
from app.services.graph_errors import GraphServiceError
from app.services.learning_graph import LearningGraph, allocate_minutes
from app.utils.datetime_utils import utc_now


def _mistake(sid, attempt_id):
    row = repo.attempt(sid, attempt_id)
    if not row:
        raise GraphServiceError("Scored attempt was not found", "ATTEMPT_NOT_FOUND")
    _, _, attempt = row
    if attempt.is_correct:
        raise GraphServiceError("A correct answer has no mistake to analyze", "CORRECT_ANSWER")
    return row


def _snapshot(sid, row):
    question, node, attempt = row
    if node.is_archived:
        raise GraphServiceError("Concept is archived", "NODE_ARCHIVED")
    graph = LearningGraph(sid)
    depths = graph.suspects(node.id)
    ids = sorted(depths, key=lambda k: (depths[k], graph.nodes[k].mastery_score, k))[:12]
    notes = {n.id: n for n in repo.source_nodes(sid, {"node_ids": ids})}
    if len(notes) != len(ids):
        raise GraphServiceError("Prerequisites changed", "DIAGNOSTIC_CHANGED")
    candidates = [{"canonical_key": notes[k].canonical_key, "title": notes[k].title,
                   "summary": notes[k].summary[:4000], "formula_latex": (notes[k].formula_latex or "")[:1000] or None,
                   "distance": depths[k], "mastery_status": graph.nodes[k].mastery_status} for k in ids]
    private = dict(PrivateQuestion().dump(question), canonical_key=node.canonical_key)
    payload = {"question": private, "user_answer": attempt.user_answer, "score": attempt.score,
               "ai_feedback": attempt.ai_feedback or question.explanation, "candidates": candidates}
    return payload, {notes[k].canonical_key: k for k in ids}


def _propose(config, payload):
    candidates = {n["canonical_key"]: n for n in payload["candidates"]}
    if not candidates:
        return payload["ai_feedback"], []
    result = _validated(MistakeAnalysis(), AiService.analyze_mistake(config, payload))
    hypotheses = result["hypotheses"]
    reasons = {item["canonical_key"]: item["reason"] for item in hypotheses}
    if not reasons:
        return result["analysis"], []
    if len(reasons) != len(hypotheses) or not reasons.keys() <= candidates.keys():
        raise AiServiceError("Invalid prerequisite hypotheses")
    targets = [{**{field: candidates[key][field] for field in ("canonical_key", "title", "summary", "formula_latex")},
                "reason": reason} for key, reason in reasons.items()]
    batch = _validated(ProbeBatch(), AiService.generate_probes(config, {"targets": targets}))
    questions = batch["questions"]
    by_key = {item["canonical_key"]: item for item in questions}
    texts = {normalized(item["question_text"]) for item in questions}
    if (by_key.keys() != reasons.keys() or len(by_key) != len(questions) or len(texts) != len(questions)
            or normalized(payload["question"]["question_text"]) in texts
            or any(item["question_type"] != "MCQ" for item in questions)):
        raise AiServiceError("Invalid prerequisite questions")
    return result["analysis"], [(by_key[key], reason) for key, reason in reasons.items()]


def _result(sid, row):
    question, node, attempt = row
    if attempt.mistake_analysis is None:
        raise GraphServiceError("Analysis was not found", "ANALYSIS_NOT_FOUND")
    suspects = LearningGraph(sid).suspects(node.id)
    probes = []
    for probe, target, answer in repo.probes(sid, question.quiz_id, question.id, attempt.session_id):
        if answer:
            state = "RULED_OUT" if answer.is_correct else "CONFIRMED"
        else:
            state = "PENDING" if target.id in suspects else "STALE"
        probes.append({"question": public_question(probe, target.is_archived), "title": target.title,
                       "reason": probe.probe_reason, "status": state, "score": answer.score if answer else None})
    status = "NO_EVIDENCE"
    if attempt.root_cause_node_id is not None:
        status = "CONFIRMED"
    elif any(item["status"] == "PENDING" for item in probes):
        status = "PENDING"
    elif probes:
        status = "INCONCLUSIVE" if any(item["status"] == "STALE" for item in probes) else "RULED_OUT"
    return {"attempt_id": attempt.id, "node_id": node.id, "quiz_id": question.quiz_id,
            "analysis": attempt.mistake_analysis, "root_cause_node_id": attempt.root_cause_node_id,
            "status": status, "probes": probes}


def analysis(actor, sid, attempt_id):
    _owned(actor, sid)
    return _result(sid, _mistake(sid, attempt_id))


@_rollback_on_error
def analyze(actor, sid, attempt_id, config):
    _owned(actor, sid)
    row = _mistake(sid, attempt_id)
    _, _, attempt = row
    if attempt.mistake_analysis is not None:
        return _result(sid, row)
    payload, ids = _snapshot(sid, row)
    if ids:
        limit_diagnostics(actor, "quiz", config["DIAGNOSTIC_QUIZZES_PER_HOUR"])
    explanation, items = _propose(config, payload)

    _owned(actor, sid, lock=True)
    row = _mistake(sid, attempt_id)
    question, _, attempt = row
    if attempt.mistake_analysis is None:
        if _snapshot(sid, row) != (payload, ids):
            raise GraphServiceError("Mistake context changed. Retry analysis.", "DIAGNOSTIC_CHANGED")
        attempt.mistake_analysis = explanation
        now = utc_now()
        probes = []
        for data, reason in items:
            probe = _new_question(data, ids[data["canonical_key"]], question.quiz_id, now)
            probe.probe_for_question_id = question.id
            probe.probe_session_id = attempt.session_id
            probe.probe_reason = reason
            probes.append(probe)
        repo.save(probes)
    response = _result(sid, row)
    db.session.commit()
    return response


def recommendations(actor, sid, duration_minutes=None):
    _owned(actor, sid)
    steps = LearningGraph(sid).path(repo.confirmed_causes(sid))
    if duration_minutes is None:
        return {"gaps": [step for step in steps if step["action"] == "REVIEW"]}
    return allocate_minutes(steps, duration_minutes)
