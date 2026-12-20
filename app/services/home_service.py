"""Prioritize real learning actions for the signed-in student's home screen."""

from app.repositories.analytics_repository import AnalyticsRepository
from app.repositories.home_repository import HomeRepository
from app.services.analytics_service import compute_streaks
from app.utils.datetime_utils import to_utc, utc_now


class HomeService:
    @staticmethod
    def get_home(user_id: str) -> dict:
        now = utc_now()
        user = HomeRepository.user(user_id)
        subjects = HomeRepository.subjects(user_id)
        nodes = HomeRepository.nodes(user_id)
        due_cards = HomeRepository.due_cards(user_id, now)
        current_streak, longest_streak = compute_streaks(
            AnalyticsRepository.activity_timestamps(user_id), now.date()
        )

        nodes_by_subject = {subject.id: [] for subject in subjects}
        for node in nodes:
            nodes_by_subject[node.subject_id].append(node)

        def needs_review(node):
            return node.mastery_status == "FRAGILE" or (
                node.mastery_status == "MASTERED" and node.next_review_at is not None
                and to_utc(node.next_review_at) <= now)

        def counts(subject):
            items = nodes_by_subject[subject.id]
            return (
                sum(node.mastery_status == "UNEXPLORED" for node in items),
                sum(node.mastery_status == "GAP" for node in items),
                sum(needs_review(node) for node in items),
            )

        graph_subjects = [subject for subject in subjects if nodes_by_subject[subject.id]]
        focus = max(graph_subjects, key=lambda subject: (*counts(subject), -subject.id), default=None)
        focus_data = None
        if focus is not None:
            unexplored, gaps, reviews = counts(focus)
            focus_data = {"id": focus.id, "name": focus.name,
                          "unlearned_count": unexplored, "gap_count": gaps,
                          "review_count": reviews}

        recommendations = []
        subject_names = {subject.id: subject.name for subject in subjects}
        due_cards = [card for card in due_cards if card.subject_id in subject_names]
        if due_cards:
            card = due_cards[0]
            recommendations.append({"type": "REVIEW_FLASHCARDS", "subject_id": card.subject_id,
                                    "node_id": card.node_id, "flashcard_id": card.id,
                                    "title": "Ôn thẻ ghi nhớ", "description": subject_names[card.subject_id],
                                    "count": len(due_cards)})

        gaps = [node for node in nodes if node.mastery_status == "GAP"]
        if gaps:
            node = gaps[0]
            recommendations.append({"type": "FILL_GAP", "subject_id": node.subject_id,
                                    "node_id": node.id, "flashcard_id": None,
                                    "title": node.title, "description": subject_names[node.subject_id],
                                    "count": len(gaps)})

        if focus is not None:
            unexplored_nodes = [node for node in nodes_by_subject[focus.id]
                                if node.mastery_status == "UNEXPLORED"]
            if unexplored_nodes:
                status_by_id = {node.id: node.mastery_status for node in nodes_by_subject[focus.id]}
                parents = {}
                for source, target in HomeRepository.prerequisites(focus.id):
                    if source in status_by_id and target in status_by_id:
                        parents.setdefault(target, []).append(source)
                ready = [node for node in unexplored_nodes if all(
                    status_by_id.get(parent) == "MASTERED" for parent in parents.get(node.id, []))]
                node = (ready or unexplored_nodes)[0]
                recommendations.append({"type": "LEARN_CONCEPT", "subject_id": focus.id,
                                        "node_id": node.id, "flashcard_id": None,
                                        "title": node.title, "description": focus.name,
                                        "count": len(unexplored_nodes)})

        if len(recommendations) < 3:
            reviews = [node for node in nodes if needs_review(node)]
            excluded = {item["node_id"] for item in recommendations if item["node_id"] is not None}
            reviews = [node for node in reviews if node.id not in excluded]
            if reviews:
                node = reviews[0]
                recommendations.append({"type": "REVIEW_CONCEPT", "subject_id": node.subject_id,
                                        "node_id": node.id, "flashcard_id": None,
                                        "title": node.title, "description": subject_names[node.subject_id],
                                        "count": len(reviews)})

        return {"full_name": user.full_name, "streak": {"current_days": current_streak,
                "longest_days": longest_streak}, "focus_subject": focus_data,
                "recommendations": recommendations[:3]}
