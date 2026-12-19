"""Rank active concepts, expand prerequisite edges and project bounded tutor evidence."""

import re
from dataclasses import dataclass, field

from app.models.learning import Subject
from app.repositories import diagnostic_repository as diagnostics, study_repository, tutor_repository
from app.services.graph_errors import GraphServiceError
from app.services.learning_graph import LearningGraph
from app.services.study_service import lesson_text


def _terms(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold())) - {"và", "có", "là", "gì", "cho", "thì", "của", "the", "is"}


def _no_context() -> None:
    raise GraphServiceError("No eligible tutor material", "NO_TUTOR_CONTEXT",
                            {"mode": ["Select available learning material for this mode."]})


@dataclass
class Evidence:
    sources: list[dict] = field(default_factory=list)
    references: dict[str, dict] = field(default_factory=dict)
    learning_path: list[str] = field(default_factory=list)
    confirmed_causes: list[str] = field(default_factory=list)

    def add(self, kind: str, ref: int, title: str, text: str, *, offset: int | None = None, **context) -> None:
        if not text.strip():
            return
        key = f"s{len(self.sources) + 1}"
        self.sources.append({"source_id": key, "kind": kind, "title": title[:255],
                             "text": text.strip()[:4000], **context})
        # Only persist a compact, server-owned citation. Never copy the full prompt into chat history.
        self.references[key] = {"kind": kind, "reference_id": ref, "title": title[:255],
                                "excerpt": text.strip()[:240]}
        if offset is not None:
            self.references[key]["offset"] = offset + len(text) - len(text.lstrip())


def _document(sid: int, scan_id: int, query: set[str]) -> Evidence:
    scan = tutor_repository.document(sid, scan_id)
    if not scan:
        raise GraphServiceError("Scan was not found", "SCAN_NOT_FOUND")
    if scan.status != "COMPLETED":
        raise GraphServiceError("Commit the scan first", "SCAN_NOT_COMPLETED")
    evidence = Evidence()
    markdown = scan.extracted_markdown or ""
    # Overlap windows to retain sentences across a boundary. Stable ties preserve reading order.
    windows = [(i, markdown[i:i + 2000]) for i in range(0, len(markdown), 1800) if markdown[i:i + 2000].strip()]
    windows.sort(key=lambda pair: -len(query & _terms(pair[1])))
    for offset, text in windows[:5]:
        evidence.add("DOCUMENT", scan_id, scan.title, text, offset=offset)
    summary = scan.document_summary
    if isinstance(summary, dict):
        parts = [summary.get("overview"), *summary.get("key_points", []), *summary.get("key_takeaways", [])]
        parts.extend(f"{f['name']} {f['latex']}" for f in summary.get("important_formulas", []))
        evidence.add("DOCUMENT", scan_id, scan.title, "\n".join(p for p in parts if p))
    if not evidence.sources:
        _no_context()
    return evidence


def _session(sid: int, session_id: int, graph: LearningGraph, evidence: Evidence) -> int:
    session = study_repository.get(sid, session_id)
    if session is None:
        raise GraphServiceError("Study session was not found", "STUDY_SESSION_NOT_FOUND")
    snapshot = session.lesson_content_json
    if not isinstance(snapshot, dict) or snapshot.get("version") not in (1, 2) or not snapshot.get("steps"):
        raise GraphServiceError("Unsupported lesson", "UNSUPPORTED_STUDY_SESSION")
    steps = snapshot["steps"]
    step = next((s for s in steps if not s.get("completed_at")), steps[-1])
    key = step["node_id"]
    if key not in graph.nodes:
        raise GraphServiceError("Lesson concept was not found", "NODE_NOT_FOUND")
    evidence.add("LESSON", session_id, graph.nodes[key].title, lesson_text(step))
    return key


def _mistake(sid: int, attempt_id: int, graph: LearningGraph, evidence: Evidence) -> int:
    row = tutor_repository.mistake(sid, attempt_id)
    if not row:
        raise GraphServiceError("Attempt was not found", "ATTEMPT_NOT_FOUND")
    if row.is_correct:
        raise GraphServiceError("Expected a mistaken attempt", "CORRECT_ANSWER")
    parts = [row.question_text[:1200]]
    if isinstance(row.options_json, list):
        parts.extend(f"{letter}. {option[:200]}" for letter, option in zip("ABCD", row.options_json)
                     if isinstance(option, str))
    parts.extend([(row.ai_feedback or "")[:800], (row.mistake_analysis or "")[:800]])
    if row.root_cause_node_id in graph.distances([row.node_id]) and row.root_cause_node_id != row.node_id:
        evidence.confirmed_causes = [graph.nodes[row.root_cause_node_id].title]
    evidence.add("MISTAKE", attempt_id, graph.nodes[row.node_id].title, "\n".join(p for p in parts if p))
    return row.node_id


def retrieve(subject: Subject, mode: str, scope: dict, query: str) -> Evidence:
    sid, terms = subject.id, _terms(query)
    if mode == "DOCUMENT_QA":
        return _document(sid, scope["scan_id"], terms)

    graph, evidence = LearningGraph(sid), Evidence()
    focus = scope.get("node_id")
    if focus is not None and focus not in graph.nodes:
        raise GraphServiceError("Active concept was not found", "NODE_NOT_FOUND")
    if mode == "STUDY_SESSION":
        focus = _session(sid, scope["session_id"], graph, evidence)
    elif mode == "MISTAKE_REVIEW":
        focus = _mistake(sid, scope["attempt_id"], graph, evidence)

    def rank(key: int) -> tuple:
        node = graph.nodes[key]
        matches = len(terms & _terms(node.title + " " + node.canonical_key.replace("_", " ")))
        return -matches, node.mastery_score, key

    ranked = sorted(graph.nodes, key=rank)
    if mode == "KNOWLEDGE_GAP":
        ranked = [k for k in ranked if graph.nodes[k].mastery_status in ("GAP", "FRAGILE")]
        if not ranked or (focus is not None and focus not in ranked):
            _no_context()

    anchors = [focus] if focus is not None else ranked[:3]
    distance = graph.distances(anchors)
    selected = anchors + sorted((k for k in distance if distance[k]), key=lambda k: (distance[k], rank(k)))
    selected = selected[:6]
    notes = {n.id: n for n in diagnostics.source_nodes(sid, {"node_ids": selected})}
    for key in selected:
        node, note = graph.nodes[key], notes.get(key)
        if not note:
            raise GraphServiceError("Concept changed during retrieval", "TUTOR_CONTEXT_CHANGED")
        parents = [graph.nodes[k].title for k in sorted(graph.parents[key]) if k in selected]
        parts = [note.summary[:2500], (note.formula_latex or "")[:1000]]
        if parents:
            parts.append("Prerequisites: " + ", ".join(parents))
        evidence.add("CONCEPT", key, node.title, "\n".join(p for p in parts if p),
                     mastery_status=node.mastery_status, mastery_score=node.mastery_score)

    if mode in ("KNOWLEDGE_GAP", "MISTAKE_REVIEW", "STUDY_SESSION"):
        path = graph.path(diagnostics.confirmed_causes(sid))
        steps = [s for s in path if s["node_id"] in distance][:8]
        evidence.learning_path = [s["title"] for s in steps]
        # A mistake review is about one attempt. Other attempts cannot confirm its cause.
        if mode != "MISTAKE_REVIEW":
            evidence.confirmed_causes = [s["title"] for s in steps if s["is_root_cause"]]
        text = " → ".join(evidence.learning_path)
        evidence.add("PATH", sid, subject.name, text)
    if not subject.summary_dirty and isinstance(subject.subject_summary, dict):
        evidence.add("SUBJECT", sid, subject.name, subject.subject_summary.get("overview") or "")
    if not evidence.sources:
        _no_context()
    return evidence
