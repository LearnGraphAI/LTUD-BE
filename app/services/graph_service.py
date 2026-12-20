import logging
import re
import unicodedata
from collections import defaultdict, deque
from sqlalchemy.exc import NoResultFound, SQLAlchemyError

from app.extensions import db
from app.models.learning import ConceptEdge, ConceptNode, DocumentEdge, DocumentScan, Subject
from app.repositories.graph_repository import GraphRepository
from app.repositories import flashcard_job_repository
from app.services.graph_errors import GraphServiceError
from app.schemas.graph_schema import serialize_edge, serialize_node, serialize_scan, serialize_source
from app.schemas.subject_schema import serialize_subject
from app.services.ai_service import AiService, AiServiceError
from app.services.concept_sources import retire_detached_nodes, sync_scan_sources
from app.services.preview_service import check_preview_capacity
from app.services.scan_cleanup import SCAN_TTL, download_ttl, drain_deletions, enqueue_deletions, expired
from app.services.storage_service import StorageService, StorageServiceError
from app.services.subject_service import SubjectService, SubjectServiceError
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


def normalize_canonical_key(text: str) -> str:
    replaced = text.replace("đ", "d").replace("Đ", "d").strip().lower()
    decomposed = unicodedata.normalize("NFD", replaced)
    ascii_only = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_only).strip("_")
    return slug or "concept"


def _has_prereq_path(adj: dict[int, set[int]], start_id: int, target_id: int) -> bool:
    if start_id == target_id:
        return True
    visited = {start_id}
    queue = deque([start_id])
    while queue:
        curr = queue.popleft()
        for nxt in adj.get(curr, ()):
            if nxt == target_id:
                return True
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return False


def _sync_edges(
    scan: DocumentScan, active: dict[str, ConceptNode], raw_edges: list[dict], warnings: list[str],
) -> tuple[list[ConceptEdge], int]:
    """Replace one scan's edge evidence before checking prerequisite cycles."""
    incoming = {}
    for raw in raw_edges:
        src = active.get(normalize_canonical_key(raw["source_canonical_key"]))
        dst = active.get(normalize_canonical_key(raw["target_canonical_key"]))
        if src is None or dst is None:
            warnings.append("Skipped orphan edge")
            continue
        if src.id == dst.id:
            warnings.append(f"Skipped self-loop on '{src.canonical_key}'")
            continue
        key = (src.id, dst.id, raw.get("relation_type", "PREREQUISITE"))
        incoming[key] = max(incoming.get(key, 0.0), float(raw.get("weight", 1.0)))

    links = defaultdict(dict)
    for source in GraphRepository.list_edge_sources(scan.subject_id):
        links[source.edge_id][source.document_id] = source

    by_id = {node.id: node for node in active.values()}
    kept = {}
    removed = []
    prerequisites = defaultdict(set)
    for edge in GraphRepository.list_edges_by_subject(scan.subject_id):
        key = (edge.source_node_id, edge.target_node_id, edge.relation_type)
        evidence = links[edge.id]
        current = evidence.get(scan.id)
        if current is not None and key not in incoming:
            GraphRepository.delete_graph_item(evidence.pop(scan.id))
        if key[0] not in by_id or key[1] not in by_id or (
            current is not None and not evidence and edge.legacy_weight is None
        ):
            for source in evidence.values():
                GraphRepository.delete_graph_item(source)
            removed.append(edge)
            continue
        kept[key] = edge
        if key[2] == "PREREQUISITE":
            prerequisites[key[0]].add(key[1])

    if removed:
        # Delete the evidence first, before PostgreSQL cascades the parent deletes.
        GraphRepository.flush()
        for edge in removed:
            GraphRepository.delete_graph_item(edge)

    created = 0
    for key in incoming:
        if key in kept:
            continue
        src, dst, kind = key
        if kind == "PREREQUISITE":
            if _has_prereq_path(prerequisites, dst, src):
                warnings.append(f"Skipped PREREQUISITE cycle edge '{by_id[src].canonical_key}' -> '{by_id[dst].canonical_key}'")
                continue
            prerequisites[src].add(dst)
        edge = ConceptEdge(subject_id=scan.subject_id, source_node_id=src, target_node_id=dst,
                           relation_type=kind, weight=incoming[key])
        GraphRepository.add(edge)
        kept[key] = edge
        created += 1

    GraphRepository.flush()
    for key, weight in incoming.items():
        edge = kept.get(key)
        if edge is None:
            continue
        evidence = links[edge.id]
        if scan.id not in evidence:
            source = DocumentEdge(document_id=scan.id, edge_id=edge.id)
            GraphRepository.add(source)
            evidence[scan.id] = source
        evidence[scan.id].source_weight = weight
    for edge in kept.values():
        weights = [source.source_weight for source in links[edge.id].values()]
        if edge.legacy_weight is not None:
            weights.append(edge.legacy_weight)
        if weights:
            edge.weight = max(weights)
    return list(kept.values()), created


def update_coverage(subject: Subject, mastered: int, total: int) -> None:
    subject.coverage_percent = round(100 * mastered / total) if total else 0
    subject.updated_at = utc_now()


def _refresh_graph(
    subject: Subject, nodes: list[ConceptNode], edges: list[ConceptEdge],
    existing_keys: set[str], config: dict, warnings: list[str], recompute: bool = True,
) -> None:
    mastered = sum(n.mastery_status == "MASTERED" for n in nodes)
    update_coverage(subject, mastered, len(nodes))
    if not nodes or not recompute:
        return

    keys = {n.id: n.canonical_key for n in nodes}
    payload = {"nodes": [], "edges": [
        {"source_canonical_key": keys[e.source_node_id], "target_canonical_key": keys[e.target_node_id],
         "relation_type": e.relation_type, "weight": e.weight} for e in edges
    ]}
    for node in nodes:
        warm = node.canonical_key in existing_keys and (node.pos_x != 0 or node.pos_y != 0)
        payload["nodes"].append({
            "canonical_key": node.canonical_key, "pos_x": node.pos_x if warm else None,
            "pos_y": node.pos_y if warm else None, "pos_z": node.pos_z if warm else None,
        })
    try:
        result = AiService.layout_graph(config, payload)
        positions = {item["canonical_key"]: item for item in result["nodes"]}
        coords = [(float(positions[k]["pos_x"]), float(positions[k]["pos_y"]),
                   float(positions[k].get("pos_z", 0.5))) for k in keys.values()]
        if not all(0 <= v <= 1 for xyz in coords for v in xyz):
            raise ValueError("Invalid coordinates")
    except (AiServiceError, KeyError, TypeError, ValueError, OverflowError):
        warnings.append("AI layout service unavailable; preserved existing coordinates")
        return
    for node, xyz in zip(nodes, coords):
        node.pos_x, node.pos_y, node.pos_z = xyz


def _compute_tier_and_radius(degree: int) -> tuple[str, float]:
    if degree >= 4:
        return "PRIMARY", 8.0
    if degree >= 2:
        return "SECONDARY", 5.5
    return "MUTED", 3.8


def _compute_graph_metrics(
    nodes: list[ConceptNode],
    edges: list[ConceptEdge],
) -> dict[int, dict]:
    node_ids = {n.id for n in nodes}
    degree_by_id: dict[int, int] = {n.id: 0 for n in nodes}
    prereq_preds: dict[int, list[int]] = {n.id: [] for n in nodes}
    prereq_succs: dict[int, list[int]] = {n.id: [] for n in nodes}
    in_degree: dict[int, int] = {n.id: 0 for n in nodes}

    for edge in edges:
        if edge.source_node_id in node_ids and edge.target_node_id in node_ids:
            degree_by_id[edge.source_node_id] += 1
            degree_by_id[edge.target_node_id] += 1
            if edge.relation_type == "PREREQUISITE":
                prereq_preds[edge.target_node_id].append(edge.source_node_id)
                prereq_succs[edge.source_node_id].append(edge.target_node_id)
                in_degree[edge.target_node_id] += 1

    levels: dict[int, int] = {nid: 0 for nid in node_ids}
    queue = deque([nid for nid, deg in in_degree.items() if deg == 0])
    while queue:
        curr = queue.popleft()
        for nxt in prereq_succs[curr]:
            levels[nxt] = max(levels[nxt], levels[curr] + 1)
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    metrics: dict[int, dict] = {}
    for node in nodes:
        tier, radius = _compute_tier_and_radius(degree_by_id[node.id])
        metrics[node.id] = {
            "level": levels[node.id],
            "tier": tier,
            "suggested_radius_dp": radius,
        }
    return metrics


def _safe_download_url(config: dict | None, storage_key: str | None, ttl: int | None = None) -> str | None:
    if ttl == 0 or not config or not storage_key or storage_key == "pending" or not StorageService.is_configured(config):
        return None
    try:
        return StorageService.generate_presigned_download_url(config, storage_key, expires_in=ttl)
    except StorageServiceError as exc:
        logger.warning("Could not generate presigned download URL: %s", exc.code)
        return None


class GraphService:
    @staticmethod
    def _verify_subject_ownership(subject_id: int, actor_id: str):
        try:
            return SubjectService.get_subject(subject_id, actor_id)
        except SubjectServiceError as exc:
            raise GraphServiceError(str(exc), exc.code, exc.errors) from exc

    @staticmethod
    def presign_scan_upload(subject_id: int, actor_id: str, values: dict, config: dict) -> dict:
        GraphService._verify_subject_ownership(subject_id, actor_id)
        mime_type = StorageService.normalize_mime_type(values["mime_type"])
        file_size_bytes = int(values["file_size_bytes"])
        max_bytes = (
            int(config.get("MAX_SCAN_PDF_SIZE_BYTES", 20 * 1024 * 1024))
            if mime_type == "application/pdf"
            else int(config.get("MAX_SCAN_IMAGE_SIZE_BYTES", 5 * 1024 * 1024))
        )
        if file_size_bytes > max_bytes:
            err_code = "FILE_TOO_LARGE" if mime_type == "application/pdf" else "IMAGE_TOO_LARGE"
            raise GraphServiceError(
                f"File size exceeds maximum limit of {max_bytes} bytes",
                err_code,
            )

        check_preview_capacity(actor_id)

        if not StorageService.is_configured(config):
            raise GraphServiceError("Object storage is not configured", "SERVICE_UNAVAILABLE")

        now = utc_now()
        original_filename = (values.get("filename") or "").strip() or None
        scan = DocumentScan(
            subject_id=subject_id,
            title=values["document_title"].strip(),
            storage_key="pending",
            mime_type=mime_type,
            file_size_bytes=file_size_bytes,
            original_filename=original_filename,
            status="PENDING",
            expires_at=now + SCAN_TTL,
            created_at=now,
        )

        try:
            GraphRepository.add(scan)
            GraphRepository.flush()
            scan.storage_key = StorageService.build_scan_object_key(actor_id, subject_id, scan.id, mime_type)
            upload_url, expires_in = StorageService.generate_presigned_upload_url(
                config,
                scan.storage_key,
                mime_type,
            )
            db.session.commit()
        except StorageServiceError as exc:
            db.session.rollback()
            raise GraphServiceError(str(exc), exc.code, exc.errors) from exc
        except SQLAlchemyError as exc:
            db.session.rollback()
            raise GraphServiceError("Could not initialize document scan", "DATABASE_UNAVAILABLE") from exc

        return {
            "scan_id": scan.id,
            "storage_key": scan.storage_key,
            "upload_url": upload_url,
            "upload_method": "PUT",
            "upload_headers": {"Content-Type": mime_type},
            "expires_in": expires_in,
        }

    @staticmethod
    def get_subject_graph(subject_id: int, actor_id: str, config: dict | None = None) -> dict:
        subject, doc_count, gap_count = GraphService._verify_subject_ownership(subject_id, actor_id)
        nodes = GraphRepository.list_nodes_by_subject(subject_id)
        edges = GraphRepository.list_edges_by_subject(subject_id)
        scans = GraphRepository.list_scans_by_subject(subject_id)
        document_ids = GraphRepository.document_ids_by_node(subject_id)

        metrics = _compute_graph_metrics(nodes, edges)
        key_by_id = {n.id: n.canonical_key for n in nodes}

        return {
            "subject": serialize_subject(subject, doc_count, gap_count),
            "nodes": [serialize_node(n, metrics.get(n.id), document_ids.get(n.id)) for n in nodes],
            "edges": [serialize_edge(e, key_by_id) for e in edges],
            "scans": [
                serialize_scan(s, file_url=_safe_download_url(config, s.storage_key), include_markdown=False)
                for s in scans
            ],
        }

    @staticmethod
    def get_scan_detail(subject_id: int, scan_id: int, actor_id: str, config: dict) -> dict:
        GraphService._verify_subject_ownership(subject_id, actor_id)
        scan = GraphRepository.get_scan(scan_id)
        if scan is None or scan.subject_id != subject_id:
            raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND")
        if expired(scan):
            raise GraphServiceError("Scan expired", "SCAN_EXPIRED")
        detail = serialize_scan(
            scan,
            file_url=_safe_download_url(config, scan.storage_key, download_ttl(scan, config)),
            include_markdown=True,
        )
        detail["concepts"] = [serialize_source(s) for s in GraphRepository.list_sources(subject_id, scan_id)]
        return detail

    @staticmethod
    def rename_scan(subject_id: int, scan_id: int, actor_id: str, title: str) -> dict:
        try:
            subject, _, _ = GraphService._verify_subject_ownership(subject_id, actor_id)
            GraphRepository.lock_subject(subject_id)
            scan = GraphRepository.lock_scan(scan_id, subject_id)
            if scan is None:
                raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND")
            if scan.status != "COMPLETED":
                raise GraphServiceError("Commit the scan first", "SCAN_NOT_COMPLETED")

            if scan.title != title:
                scan.title = title
                subject.invalidate_summary()
            data = {"id": scan.id, "subject_id": subject_id, "title": scan.title}
            db.session.commit()
            return data
        except NoResultFound as exc:
            db.session.rollback()
            raise GraphServiceError("Subject was not found", "SUBJECT_NOT_FOUND") from exc
        except GraphServiceError:
            db.session.rollback()
            raise
        except SQLAlchemyError as exc:
            db.session.rollback()
            logger.warning("Could not update the document title due to a database error (%s)", type(exc).__name__)
            raise GraphServiceError("Could not update document title", "DATABASE_UNAVAILABLE") from exc

    @staticmethod
    def delete_scan(subject_id: int, scan_id: int, actor_id: str, config: dict) -> None:
        subject, _, _ = GraphService._verify_subject_ownership(subject_id, actor_id)
        GraphRepository.lock_subject(subject_id)
        scan = GraphRepository.lock_scan(scan_id, subject_id)
        if scan is None or scan.subject_id != subject_id:
            raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND")

        storage_key = scan.storage_key
        try:
            enqueue_deletions([storage_key])
            if scan.status == "COMPLETED":
                subject.invalidate_summary()
                nodes = GraphRepository.list_nodes_by_subject(subject_id)
                warnings, _, detached = sync_scan_sources(scan, nodes, {}, utc_now())
                active = {n.canonical_key: n for n in nodes if n.id not in detached}
                edges, _ = _sync_edges(scan, active, [], warnings)
                retire_detached_nodes(subject_id, nodes, detached)
                _refresh_graph(subject, list(active.values()), edges, set(active), config, warnings)
                if warnings:
                    logger.warning("Scan removal graph refresh returned %d warnings", len(warnings))
            GraphRepository.delete_scan(scan)
            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            raise GraphServiceError("Could not delete document scan", "DATABASE_UNAVAILABLE") from exc

        drain_deletions(config, [storage_key])

    @staticmethod
    def commit_graph(subject_id: int, actor_id: str, values: dict, config: dict) -> dict:
        subject, _doc_count, _gap_count = GraphService._verify_subject_ownership(subject_id, actor_id)
        GraphRepository.lock_subject(subject_id)
        scan = GraphRepository.lock_scan(values["scan_id"], subject_id)
        if scan is None or scan.subject_id != subject_id:
            raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND")

        if scan.status == "FAILED":
            raise GraphServiceError("Failed document scan cannot be reused", "SCAN_FAILED")

        now = utc_now()
        warnings: list[str] = []

        if expired(scan):
            raise GraphServiceError("Scan expired", "SCAN_EXPIRED")
        if scan.status == "PREVIEW" and scan.preview_data:
            if "nodes" in values:
                raise GraphServiceError("Submit only scan_id for previews", "VALIDATION_ERROR",
                                            {"nodes": ["Submit only scan_id for previews."]})
            values = {"nodes": scan.preview_data["nodes"], "edges": scan.preview_data.get("edges", [])}
            scan.confirmed_at = now
            scan.preview_data = None
            scan.expires_at = None
        elif not (scan.status in ("PENDING", "COMPLETED") and scan.expires_at is None
                  and scan.confirmed_at is None and "nodes" in values):
            # Only pre-migration manual snapshots can still use the old full-body contract.
            raise GraphServiceError("Scan has no active preview", "SCAN_NOT_IN_PREVIEW")

        previous_source = (scan.status, scan.title, scan.extracted_markdown, scan.document_summary)
        if values.get("document_title"):
            scan.title = values["document_title"].strip()
        if values.get("extracted_markdown") and values["extracted_markdown"] != scan.extracted_markdown:
            scan.document_summary = None
        if values.get("document_summary") is not None:
            scan.document_summary = values["document_summary"]
        if values.get("extracted_markdown") or scan.extracted_markdown is None:
            scan.extracted_markdown = values.get("extracted_markdown") or ""
        scan.status = "COMPLETED"

        try:
            GraphRepository.flush()

            existing_nodes = GraphRepository.list_nodes_by_subject(subject_id, include_archived=True)
            node_by_key: dict[str, ConceptNode] = {n.canonical_key: n for n in existing_nodes}
            pre_existing_keys = {n.canonical_key for n in existing_nodes if not n.is_archived}

            new_nodes = []
            nodes_updated = 0

            raw_by_key = {}
            notes_by_key = {}
            for raw_node in values["nodes"]:
                key = normalize_canonical_key(raw_node["canonical_key"])
                notes_by_key.setdefault(key, {})[raw_node["summary"].strip()] = None
                entry = raw_by_key.setdefault(key, dict(raw_node))
                entry["formula_latex"] = entry.get("formula_latex") or raw_node.get("formula_latex")

            for key, raw_node in raw_by_key.items():
                raw_node["summary"] = "\n\n".join(notes_by_key[key])
                existing = node_by_key.get(key)
                if existing is not None:
                    existing.is_archived = False
                    nodes_updated += 1
                else:
                    created_node = ConceptNode(
                        subject_id=subject_id,
                        document_id=scan.id,
                        canonical_key=key,
                        title=raw_node["title"].strip(),
                        summary=raw_node["summary"].strip(),
                        formula_latex=raw_node.get("formula_latex"),
                        mastery_status="UNEXPLORED",
                        mastery_score=0,
                        pos_x=float(raw_node.get("pos_x", 0.5)),
                        pos_y=float(raw_node.get("pos_y", 0.5)),
                        pos_z=float(raw_node.get("pos_z", 0.5)),
                        created_at=now,
                    )
                    GraphRepository.add(created_node)
                    node_by_key[key] = created_node
                    new_nodes.append(created_node)

            GraphRepository.flush()

            incoming = {node_by_key[key].id: raw for key, raw in raw_by_key.items()}
            source_warnings, notes_changed, detached = sync_scan_sources(scan, list(node_by_key.values()), incoming, now, config)
            warnings.extend(source_warnings)
            # Legacy scans without Markdown may have summaries derived from the source notes.
            if (previous_source[0] == "COMPLETED" and notes_changed and not (scan.extracted_markdown or "").strip()
                    and not values.get("document_summary")):
                scan.document_summary = None
            if previous_source != (scan.status, scan.title, scan.extracted_markdown, scan.document_summary):
                subject.invalidate_summary()
            GraphRepository.flush()
            document_ids = GraphRepository.document_ids_by_node(subject_id)

            active = {key: n for key, n in node_by_key.items() if not n.is_archived and n.id not in detached}
            all_edges, edges_created = _sync_edges(scan, active, values.get("edges", []), warnings)
            retire_detached_nodes(subject_id, list(node_by_key.values()), detached)
            all_nodes = list(active.values())
            key_by_id = {n.id: n.canonical_key for n in all_nodes}
            _refresh_graph(subject, all_nodes, all_edges, pre_existing_keys, config, warnings,
                           recompute=bool(config.get("AI_INTERNAL_API_KEY")) and values.get("recompute_layout", True))
            job_id = flashcard_job_repository.enqueue(subject_id, [node.id for node in new_nodes], now)
            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            raise GraphServiceError("Could not commit knowledge graph", "DATABASE_UNAVAILABLE") from exc

        doc_count = len(GraphRepository.list_scans_by_subject(subject_id))
        gap_count = sum(1 for n in all_nodes if n.mastery_status == "GAP")
        metrics = _compute_graph_metrics(all_nodes, all_edges)
        return {
            "subject": serialize_subject(subject, doc_count, gap_count),
            "scan": serialize_scan(
                scan,
                file_url=_safe_download_url(config, scan.storage_key),
                include_markdown=True,
            ),
            "nodes": [serialize_node(n, metrics.get(n.id), document_ids.get(n.id)) for n in all_nodes],
            "edges": [serialize_edge(e, key_by_id) for e in all_edges],
            "flashcard_generation": {
                "job_id": job_id,
                "status": "PENDING" if job_id is not None else "SKIPPED",
                "total_nodes": len(new_nodes),
                "reason": None if job_id is not None else "NO_NEW_NODES",
            },
            "stats": {
                "nodes_created": len(new_nodes),
                "nodes_updated": nodes_updated,
                "edges_created": edges_created,
                "total_nodes": len(all_nodes),
                "total_edges": len(all_edges),
            },
            "warnings": warnings,
        }
