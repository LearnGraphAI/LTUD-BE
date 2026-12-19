"""Active, subject-local prerequisites. An edge points from prerequisite to dependent."""

from collections import deque
from heapq import heapify, heappop, heappush

from app.repositories import diagnostic_repository as repo
from app.services.graph_errors import GraphServiceError


class LearningGraph:
    def __init__(self, sid: int):
        self.nodes = repo.active_nodes(sid)
        self.parents = {key: [] for key in self.nodes}
        for source, target in repo.prerequisites(sid):
            if source in self.nodes and target in self.nodes:
                self.parents[target].append(source)

    def distances(self, starts) -> dict[int, int]:
        distance = {key: 0 for key in starts if key in self.nodes}
        queue = deque(distance)
        while queue:
            current = queue.popleft()
            for parent in self.parents[current]:
                if parent not in distance:
                    distance[parent] = distance[current] + 1
                    queue.append(parent)
        return distance

    def suspects(self, node_id: int) -> dict[int, int]:
        distances = self.distances([node_id])
        return {key: depth for key, depth in distances.items()
                if depth and self.nodes[key].mastery_status != "MASTERED"}

    def path(self, causes: list) -> list[dict]:
        gaps = {key for key, node in self.nodes.items() if node.mastery_status in ("GAP", "FRAGILE")}
        relevant = self.distances(gaps)
        # Discard historical links that no longer exist in the active graph.
        by_source = {}
        for source, cause in causes:
            if source in gaps and cause in gaps and source != cause:
                by_source.setdefault(source, set()).add(cause)
        roots = set()
        for source, candidates in by_source.items():
            roots.update(candidates.intersection(self.distances([source])))
        priority = self.distances(roots)

        def rank(key):
            node = self.nodes[key]
            # Resolve already-mastered dependencies before ranking visible steps.
            return (node.mastery_status != "MASTERED", key not in roots, key not in priority,
                    node.mastery_score, key)

        pending = {key: len(self.parents[key]) for key in relevant}
        children = {key: [] for key in relevant}
        for key in relevant:
            for parent in self.parents[key]:
                children[parent].append(key)
        ready = [rank(key) for key, count in pending.items() if count == 0]
        heapify(ready)
        result = []
        while ready:
            key = heappop(ready)[-1]
            del pending[key]
            node = self.nodes[key]
            if node.mastery_status != "MASTERED":
                result.append({"node_id": key, "title": node.title, "mastery_score": node.mastery_score,
                               "mastery_status": node.mastery_status, "is_root_cause": key in roots,
                               "action": "REVIEW" if key in gaps else "CHECK_PREREQUISITE"})
            for child in children[key]:
                pending[child] -= 1
                if not pending[child]:
                    heappush(ready, rank(child))
        if pending:
            raise GraphServiceError("Cycle in prerequisite graph", "PREREQUISITE_CYCLE")
        return result


def allocate_minutes(steps: list[dict], budget: int) -> dict:
    # Reserve two minutes per step. Split the rest proportionally by largest remainder.
    chosen = steps[:budget // 2]
    if chosen:
        extra = budget - 2 * len(chosen)
        weights = [max(1, 100 - step["mastery_score"]) if step["action"] == "REVIEW" else 50 for step in chosen]
        total = sum(weights)
        shares = [divmod(extra * weight, total) for weight in weights]
        order = sorted(range(len(chosen)), key=lambda i: -shares[i][1])
        bonus = set(order[:extra - sum(whole for whole, _ in shares)])
        chosen = [dict(step, minutes=2 + shares[i][0] + int(i in bonus)) for i, step in enumerate(chosen)]
    return {"duration_minutes": budget, "allocated_minutes": budget if chosen else 0,
            "remaining_count": len(steps) - len(chosen), "steps": chosen}
