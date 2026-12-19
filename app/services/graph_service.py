import logging
import re
import unicodedata
from collections import deque
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.learning import ConceptEdge, ConceptNode, DocumentScan
from app.repositories.graph_repository import GraphRepository
from app.schemas.graph_schema import serialize_edge, serialize_node, serialize_scan
from app.schemas.subject_schema import serialize_subject
from app.services.ai_service import AiService, AiServiceError
from app.services.storage_service import StorageService, StorageServiceError
from app.services.subject_service import SubjectService, SubjectServiceError
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


class GraphServiceError(Exception):
    def __init__(self, message: str, code: str, status_code: int, errors=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.errors = errors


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


def _safe_download_url(config: dict | None, storage_key: str | None) -> str | None:
    if not config or not storage_key or storage_key == "pending" or not StorageService.is_configured(config):
        return None
    try:
        return StorageService.generate_presigned_download_url(config, storage_key)
    except StorageServiceError as exc:
        logger.warning("Could not generate presigned download URL: %s", exc.code)
        return None


class GraphService:
    @staticmethod
    def _verify_subject_ownership(subject_id: int, actor_id: str):
        try:
            return SubjectService.get_subject(subject_id, actor_id)
        except SubjectServiceError as exc:
            raise GraphServiceError(str(exc), exc.code, exc.status_code, exc.errors) from exc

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
                413,
            )

        if not StorageService.is_configured(config):
            raise GraphServiceError("Object storage is not configured", "SERVICE_UNAVAILABLE", 503)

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
            raise GraphServiceError(str(exc), exc.code, exc.status_code, exc.errors) from exc
        except SQLAlchemyError as exc:
            db.session.rollback()
            raise GraphServiceError("Could not initialize document scan", "DATABASE_UNAVAILABLE", 503) from exc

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

        metrics = _compute_graph_metrics(nodes, edges)
        key_by_id = {n.id: n.canonical_key for n in nodes}

        return {
            "subject": serialize_subject(subject, doc_count, gap_count),
            "nodes": [serialize_node(n, metrics.get(n.id)) for n in nodes],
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
            raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND", 404)
        return serialize_scan(
            scan,
            file_url=_safe_download_url(config, scan.storage_key),
            include_markdown=True,
        )

    @staticmethod
    def delete_scan(subject_id: int, scan_id: int, actor_id: str, config: dict) -> None:
        GraphService._verify_subject_ownership(subject_id, actor_id)
        scan = GraphRepository.get_scan(scan_id)
        if scan is None or scan.subject_id != subject_id:
            raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND", 404)

        storage_key = scan.storage_key
        try:
            GraphRepository.delete_scan(scan)
            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            raise GraphServiceError("Could not delete document scan", "DATABASE_UNAVAILABLE", 503) from exc

        StorageService.delete_objects(config, [storage_key])

    @staticmethod
    def commit_graph(subject_id: int, actor_id: str, values: dict, config: dict) -> dict:
        subject, _doc_count, _gap_count = GraphService._verify_subject_ownership(subject_id, actor_id)
        scan = GraphRepository.get_scan(values["scan_id"])
        if scan is None or scan.subject_id != subject_id:
            raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND", 404)

        if scan.status == "FAILED":
            raise GraphServiceError("Failed document scan cannot be reused", "SCAN_FAILED", 409)

        now = utc_now()
        warnings: list[str] = []

        if values.get("document_title"):
            scan.title = values["document_title"].strip()
        scan.extracted_markdown = values.get("extracted_markdown") or ""
        scan.status = "COMPLETED"

        try:
            GraphRepository.flush()

            existing_nodes = GraphRepository.list_nodes_by_subject(subject_id)
            node_by_key: dict[str, ConceptNode] = {n.canonical_key: n for n in existing_nodes}
            pre_existing_keys: set[str] = set(node_by_key.keys())

            nodes_created = 0
            nodes_updated = 0

            for raw_node in values["nodes"]:
                key = normalize_canonical_key(raw_node["canonical_key"])

                existing = node_by_key.get(key)
                if existing is not None:
                    existing.title = raw_node["title"].strip()
                    existing.summary = raw_node["summary"].strip()
                    if raw_node.get("formula_latex") is not None:
                        existing.formula_latex = raw_node["formula_latex"]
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
                    nodes_created += 1

            GraphRepository.flush()

            existing_edges = GraphRepository.list_edges_by_subject(subject_id)
            edge_by_triplet: dict[tuple[int, int, str], ConceptEdge] = {
                (e.source_node_id, e.target_node_id, e.relation_type): e for e in existing_edges
            }
            prereq_adj: dict[int, set[int]] = {}
            for e in existing_edges:
                if e.relation_type == "PREREQUISITE":
                    prereq_adj.setdefault(e.source_node_id, set()).add(e.target_node_id)

            edges_created = 0
            for raw_edge in values.get("edges", []):
                src_key = normalize_canonical_key(raw_edge["source_canonical_key"])
                tgt_key = normalize_canonical_key(raw_edge["target_canonical_key"])
                if src_key == tgt_key:
                    warnings.append(f"Skipped self-loop on '{src_key}'")
                    continue
                src_node = node_by_key.get(src_key)
                tgt_node = node_by_key.get(tgt_key)
                if src_node is None or tgt_node is None:
                    warnings.append(f"Skipped orphan edge '{src_key}' -> '{tgt_key}'")
                    continue

                rel_type = raw_edge.get("relation_type", "PREREQUISITE")
                weight = float(raw_edge.get("weight", 1.0))
                triplet = (src_node.id, tgt_node.id, rel_type)

                existing_edge = edge_by_triplet.get(triplet)
                if existing_edge is not None:
                    existing_edge.weight = max(existing_edge.weight, weight)
                    continue

                if rel_type == "PREREQUISITE" and _has_prereq_path(prereq_adj, tgt_node.id, src_node.id):
                    warnings.append(f"Skipped PREREQUISITE cycle edge '{src_key}' -> '{tgt_key}'")
                    continue

                new_edge = ConceptEdge(
                    subject_id=subject_id,
                    source_node_id=src_node.id,
                    target_node_id=tgt_node.id,
                    relation_type=rel_type,
                    weight=weight,
                )
                GraphRepository.add(new_edge)
                edge_by_triplet[triplet] = new_edge
                if rel_type == "PREREQUISITE":
                    prereq_adj.setdefault(src_node.id, set()).add(tgt_node.id)
                edges_created += 1

            GraphRepository.flush()

            all_nodes = list(node_by_key.values())
            all_edges = list(edge_by_triplet.values())
            key_by_id = {n.id: n.canonical_key for n in all_nodes}

            if values.get("recompute_layout", True) and config.get("AI_INTERNAL_API_KEY"):
                layout_payload = {
                    "nodes": [
                        {
                            "canonical_key": n.canonical_key,
                            "pos_x": n.pos_x if (n.canonical_key in pre_existing_keys and (n.pos_x != 0.0 or n.pos_y != 0.0)) else None,
                            "pos_y": n.pos_y if (n.canonical_key in pre_existing_keys and (n.pos_x != 0.0 or n.pos_y != 0.0)) else None,
                            "pos_z": n.pos_z if (n.canonical_key in pre_existing_keys and (n.pos_x != 0.0 or n.pos_y != 0.0)) else None,
                        }
                        for n in all_nodes
                    ],
                    "edges": [
                        {
                            "source_canonical_key": key_by_id[e.source_node_id],
                            "target_canonical_key": key_by_id[e.target_node_id],
                            "relation_type": e.relation_type,
                            "weight": e.weight,
                        }
                        for e in all_edges
                    ],
                }
                try:
                    layout_data = AiService.layout_graph(config, layout_payload)
                    for item in (layout_data or {}).get("nodes", []):
                        k = item.get("canonical_key")
                        if k in node_by_key:
                            node_by_key[k].pos_x = float(item["pos_x"])
                            node_by_key[k].pos_y = float(item["pos_y"])
                            if item.get("pos_z") is not None:
                                node_by_key[k].pos_z = float(item["pos_z"])
                except AiServiceError:
                    warnings.append("AI layout service unavailable; preserved existing coordinates")

            mastered_count = sum(1 for n in all_nodes if n.mastery_status == "MASTERED")
            subject.coverage_percent = round(100 * mastered_count / len(all_nodes)) if all_nodes else 0
            subject.updated_at = now

            db.session.commit()
        except SQLAlchemyError as exc:
            db.session.rollback()
            raise GraphServiceError("Could not commit knowledge graph", "DATABASE_UNAVAILABLE", 503) from exc

        doc_count = sum(
            scan.status == "COMPLETED" for scan in GraphRepository.list_scans_by_subject(subject_id)
        )
        gap_count = sum(1 for n in all_nodes if n.mastery_status == "GAP")
        metrics = _compute_graph_metrics(all_nodes, all_edges)
        return {
            "subject": serialize_subject(subject, doc_count, gap_count),
            "scan": serialize_scan(
                scan,
                file_url=_safe_download_url(config, scan.storage_key),
                include_markdown=True,
            ),
            "nodes": [serialize_node(n, metrics.get(n.id)) for n in all_nodes],
            "edges": [serialize_edge(e, key_by_id) for e in all_edges],
            "stats": {
                "nodes_created": nodes_created,
                "nodes_updated": nodes_updated,
                "edges_created": edges_created,
                "total_nodes": len(all_nodes),
                "total_edges": len(all_edges),
            },
            "warnings": warnings,
        }
