"""Keep original scan notes separate from the subject-level concept summary."""

from collections import defaultdict
from datetime import datetime

from app.models.learning import ConceptNode, DocumentConcept, DocumentScan
from app.repositories.graph_repository import GraphRepository
from app.services.ai_service import AiService, AiServiceError


def _merge_batch(config: dict, pending: dict[str, tuple[ConceptNode, list[str]]], warnings: list[str]) -> None:
    """Only replace the lossless local fallback after validating the entire AI response."""
    concepts = [{"canonical_key": key, "summaries": texts} for key, (_, texts) in pending.items()]
    try:
        result = AiService.merge_summaries(config, {"concepts": concepts})
        rows = result.get("concepts") if isinstance(result, dict) else None
        if not isinstance(rows, list) or len(rows) != len(pending):
            raise AiServiceError("Incomplete concept summaries")
        merged = {}
        for row in rows:
            if not isinstance(row, dict):
                raise AiServiceError("Invalid concept summary")
            key, text = row.get("canonical_key"), row.get("summary")
            if (not isinstance(key, str) or key not in pending or key in merged
                    or not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000 or "\x00" in text):
                raise AiServiceError("Invalid concept summary")
            merged[key] = text.strip()
    except AiServiceError:
        warnings.append("Could not merge concept summaries with AI; kept distinct source notes")
        return
    for key, text in merged.items():
        node, originals = pending[key]
        # A verbatim echo of just one source may silently discard the other sources.
        if text not in originals or all(part in text for part in originals):
            node.summary = text
        else:
            warnings.append("Incomplete AI summary; kept distinct source notes")


def sync_scan_sources(
    scan: DocumentScan,
    nodes: list[ConceptNode],
    incoming: dict[int, dict],
    now: datetime,
    config: dict | None = None,
) -> tuple[list[str], bool, set[int]]:
    """Replace this scan's snapshot and rebuild only changed concepts from original sources."""
    by_node = {node.id: node for node in nodes}
    sources = defaultdict(dict)
    changed = set()
    warnings = []
    for link in GraphRepository.list_sources(scan.subject_id, scan.id, set(incoming)):
        if link.document_id == scan.id and link.node_id not in incoming:
            GraphRepository.delete_source(link)
            changed.add(link.node_id)
        else:
            sources[link.node_id][link.document_id] = link

    for node_id, raw in incoming.items():
        link = sources[node_id].get(scan.id)
        summary = raw["summary"].strip()
        title = raw["title"].strip()
        formula = (raw.get("formula_latex") or "").strip() or None
        if link is None:
            link = DocumentConcept(document_id=scan.id, node_id=node_id, created_at=now)
            GraphRepository.add(link)
            sources[node_id][scan.id] = link
        elif link.source_summary == summary and link.source_formula_latex == formula and link.source_title == title:
            continue
        link.source_title = title
        link.source_summary = summary
        link.source_formula_latex = formula
        changed.add(node_id)

    pending = {}
    detached = set()
    budget = 60000
    for node_id in sorted(changed):
        node = by_node[node_id]
        links = list(sources[node_id].values())
        if node.document_id not in sources[node_id]:
            node.document_id = links[0].document_id if links else None
        if not links:
            detached.add(node_id)
            continue
        node.title = next((link.source_title for link in reversed(links) if link.source_title), node.title)
        texts = list(dict.fromkeys(link.source_summary for link in links if link.source_summary.strip()))
        node.summary = "\n\n".join(texts)
        node.formula_latex = next((link.source_formula_latex for link in links if link.source_formula_latex), None)
        if len(texts) < 2 or not config or not config.get("AI_INTERNAL_API_KEY"):
            continue
        size = sum(map(len, texts))
        if len(pending) >= 50 or len(texts) > 50 or size > budget or any(len(t) > 4000 for t in texts):
            warnings.append("Concept summary exceeded AI batch limit; kept distinct source notes")
            continue
        pending[node.canonical_key] = (node, texts)
        budget -= size

    if pending:
        _merge_batch(config, pending, warnings)
    return warnings, bool(changed), detached


def retire_detached_nodes(subject_id: int, nodes: list[ConceptNode], detached: set[int]) -> None:
    """Called after removing incident edges. Never cascade-delete learning history."""
    if not detached:
        return
    protected = GraphRepository.history_ids(subject_id, detached)
    for node in nodes:
        if node.id not in detached:
            continue
        if (node.id in protected or node.mastery_status != "UNEXPLORED" or node.mastery_score
                or node.last_reviewed_at is not None or node.next_review_at is not None):
            node.is_archived = True
        else:
            GraphRepository.delete_graph_item(node)
