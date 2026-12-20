from datetime import datetime, timezone
from types import SimpleNamespace

from app.services import home_service


def test_home_prioritizes_active_graph_and_actionable_concept(monkeypatch):
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    subjects = [SimpleNamespace(id=1, name="Empty"), SimpleNamespace(id=2, name="Math")]
    nodes = [
        SimpleNamespace(id=10, subject_id=2, title="Basics", mastery_status="UNEXPLORED",
                        next_review_at=None),
        SimpleNamespace(id=11, subject_id=2, title="Advanced", mastery_status="UNEXPLORED",
                        next_review_at=None),
        SimpleNamespace(id=12, subject_id=2, title="Old topic", mastery_status="MASTERED",
                        next_review_at=now),
    ]
    monkeypatch.setattr(home_service, "utc_now", lambda: now)
    monkeypatch.setattr(home_service.HomeRepository, "user", lambda _: SimpleNamespace(full_name="Learner"))
    monkeypatch.setattr(home_service.HomeRepository, "subjects", lambda _: subjects)
    monkeypatch.setattr(home_service.HomeRepository, "nodes", lambda _: nodes)
    monkeypatch.setattr(home_service.HomeRepository, "due_cards", lambda *_: [])
    monkeypatch.setattr(home_service.HomeRepository, "prerequisites", lambda _: [(10, 11)])
    monkeypatch.setattr(home_service.AnalyticsRepository, "activity_timestamps", lambda _: [])

    result = home_service.HomeService.get_home("user")

    assert result["full_name"] == "Learner"
    assert result["focus_subject"] == {"id": 2, "name": "Math", "unlearned_count": 2,
                                        "gap_count": 0, "review_count": 1}
    assert [(item["type"], item["node_id"]) for item in result["recommendations"]] == [
        ("LEARN_CONCEPT", 10), ("REVIEW_CONCEPT", 12)]


def test_focus_ranks_unlearned_then_gaps_then_reviews(monkeypatch):
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    subjects = [SimpleNamespace(id=i, name=str(i)) for i in range(1, 5)]
    statuses = {1: ["UNEXPLORED", "UNEXPLORED"],
                2: ["UNEXPLORED", "GAP", "GAP", "GAP"],
                3: ["UNEXPLORED", "UNEXPLORED", "GAP"],
                4: ["UNEXPLORED", "UNEXPLORED", "GAP", "FRAGILE"]}
    nodes = [SimpleNamespace(id=subject_id * 10 + offset, subject_id=subject_id,
                             title="Topic", mastery_status=status, next_review_at=None)
             for subject_id, values in statuses.items() for offset, status in enumerate(values)]
    monkeypatch.setattr(home_service, "utc_now", lambda: now)
    monkeypatch.setattr(home_service.HomeRepository, "user", lambda _: SimpleNamespace(full_name="Learner"))
    monkeypatch.setattr(home_service.HomeRepository, "subjects", lambda _: subjects)
    monkeypatch.setattr(home_service.HomeRepository, "nodes", lambda _: nodes)
    monkeypatch.setattr(home_service.HomeRepository, "due_cards", lambda *_: [])
    monkeypatch.setattr(home_service.HomeRepository, "prerequisites", lambda _: [])
    monkeypatch.setattr(home_service.AnalyticsRepository, "activity_timestamps", lambda _: [])

    assert home_service.HomeService.get_home("user")["focus_subject"]["id"] == 4
