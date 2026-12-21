"""Run python -m scripts.seed_demo from the backend root on local PostgreSQL."""

import secrets
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import click
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models.auth import AuthRateLimit, AuthSession, OtpChallenge, PasswordResetGrant
from app.models.flashcard import (
    Flashcard, FlashcardGenerationJob, FlashcardReminderSetting, FlashcardReview,
)
from app.models.learning import (
    ConceptEdge, ConceptNode, DiagnosticQuestion, DocumentConcept, DocumentEdge,
    DocumentScan, PendingStorageDeletion, QuizAttempt, StudySession, Subject,
)
from app.models.tutor import TutorConversation, TutorMessage
from app.models.user import User
from app.services.flashcard_service import apply_sm2
from app.services.scan_cleanup import SCAN_TTL
from app.utils.datetime_utils import iso_utc, utc_now

EMAIL = "demo@example.com"
DAY = timedelta(days=1)
LOGIN_FILE = Path(".venv/demo-login.txt")


def insert(row):
    db.session.add(row)
    db.session.flush()
    return row


def account(password, now):
    past = now - 14 * DAY
    user = insert(User(id=uuid4().hex, email=EMAIL, full_name="Minh An", major="Công nghệ thông tin",
                       auth_provider="EMAIL", email_verified_at=past, created_at=past, auth_version=1,
                       password_hash=generate_password_hash(password, method="scrypt")))
    reset = past + DAY
    used = reset + timedelta(minutes=2)
    challenge = insert(OtpChallenge(challenge_id=uuid4().hex, email=EMAIL, user_id=user.id,
                                    purpose="PASSWORD_RESET", delivery_status="SENT", created_at=reset,
                                    expires_at=reset + timedelta(minutes=5), consumed_at=used))
    insert(PasswordResetGrant(user_id=user.id, challenge_id=challenge.challenge_id, auth_version=0,
                              token_digest=secrets.token_hex(32), consumed_at=used + timedelta(minutes=1),
                              expires_at=used + timedelta(minutes=10)))
    insert(AuthSession(id=uuid4().hex, user_id=user.id, refresh_jti=uuid4().hex, auth_version=0,
                       expires_at=past + 7 * DAY, revoked_at=used + timedelta(minutes=1)))
    insert(AuthRateLimit(bucket_key=f"demo:{user.id}", window_start=reset, attempts=1,
                         expires_at=reset + timedelta(hours=1)))
    return user


def course(user, now):
    start = now - 10 * DAY
    insert(Subject(user_id=user.id, name="Mạng máy tính", code="NET101", color_hex="#0D9488",
                   created_at=start, updated_at=start))
    subject = insert(Subject(user_id=user.id, name="Cấu trúc dữ liệu", code="DSA101",
                             coverage_percent=20, created_at=start, updated_at=now))
    topics = [
        ("array", "Mảng", "Mảng cho phép truy cập phần tử theo chỉ số trong O(1).", "MASTERED", 100),
        ("queue", "Hàng đợi", "FIFO lấy phần tử vào trước ra trước.", "GAP", 0),
        ("bfs", "Duyệt theo chiều rộng", "BFS dùng hàng đợi để duyệt lần lượt từng tầng.", "GAP", 0),
        ("stack", "Ngăn xếp", "LIFO lấy phần tử vào sau cùng ra trước.", "FRAGILE", 60),
        ("dfs", "Duyệt theo chiều sâu", "DFS dùng ngăn xếp hoặc đệ quy để đi sâu từng nhánh.", "UNEXPLORED", 0),
    ]
    notes = [topic[2] for topic in topics]
    overview = "So sánh mảng, hàng đợi và ngăn xếp khi duyệt đồ thị."
    takeaways = ["Dùng FIFO cho BFS và LIFO cho DFS."]
    scan = insert(DocumentScan(
        subject_id=subject.id, title="Cấu trúc tuyến tính và duyệt đồ thị", status="COMPLETED",
        storage_key=f"demo/{user.id}/graph.pdf", original_filename="graph.pdf", mime_type="application/pdf",
        extracted_markdown="\n\n".join(notes), created_at=start, confirmed_at=start,
        document_summary=dict(overview=overview, key_points=notes, key_takeaways=takeaways, important_formulas=[])))
    subject.subject_summary = dict(overview=overview, key_takeaways=takeaways, source_document_ids=[scan.id],
                                   topics=[dict(title=scan.title, concepts=[topic[1] for topic in topics])])
    subject.summary_dirty = False
    subject.summary_updated_at = start
    draft = dict(title="Danh sách liên kết", canonical_key="linked_list",
                 summary="Mỗi nút lưu dữ liệu và con trỏ tới nút kế tiếp.")
    insert(DocumentScan(subject_id=subject.id, title=draft["title"], status="PREVIEW",
                        storage_key=f"demo/{user.id}/list.jpg", original_filename="list.jpg",
                        preview_data=dict(nodes=[draft], edges=[], warnings=[]), extracted_markdown=draft["summary"],
                        created_at=now, expires_at=now + SCAN_TTL))
    # Keep the synthetic key out of the live cleanup worker's due queue.
    insert(PendingStorageDeletion(storage_key=f"demo/{user.id}/unused.jpg", created_at=now,
                                  next_attempt_at=now + 36500 * DAY))
    nodes = []
    for i, (key, title, summary, status, score) in enumerate(topics):
        reviewed = status != "UNEXPLORED"
        node = insert(ConceptNode(
            subject_id=subject.id, document_id=scan.id, canonical_key=key, title=title, summary=summary,
            mastery_status=status, mastery_score=score, created_at=start, pos_x=i % 3 / 3, pos_y=i // 3 / 2,
            last_reviewed_at=now - 2 * DAY if reviewed else None,
            next_review_at=now + 5 * DAY if score == 100 else now - DAY if reviewed else None))
        nodes.append(node)
        insert(DocumentConcept(document_id=scan.id, node_id=node.id, source_title=title,
                               source_summary=summary, created_at=start))
    for src, dst, kind in [(0, 1, "RELATED"), (1, 2, "PREREQUISITE"), (3, 4, "PREREQUISITE"), (2, 4, "RELATED")]:
        edge = insert(ConceptEdge(subject_id=subject.id, source_node_id=nodes[src].id,
                                  target_node_id=nodes[dst].id, relation_type=kind))
        insert(DocumentEdge(document_id=scan.id, edge_id=edge.id, source_weight=1, created_at=start))
    return subject, nodes


def learning(nodes, now):
    quiz = uuid4().hex
    when = now - 2 * DAY
    prompts = [
        ("Truy cập mảng theo chỉ số có độ phức tạp nào?", ["O(1)", "O(n)", "O(n²)", "O(log n)"], "A"),
        ("Thêm 2, 5, 8 vào hàng đợi trống. Lấy ra số nào trước?", ["8", "5", "2", "0"], "C"),
        ("BFS dùng cấu trúc nào?", ["Ngăn xếp", "Hàng đợi", "Cây", "Tập hợp"], "B"),
        ("Giải thích nguyên tắc LIFO.", None, nodes[3].summary),
        ("Cấu trúc nào mô phỏng đệ quy trong DFS?", ["Mảng", "Hàng đợi", "Ngăn xếp", "Heap"], "C"),
    ]
    questions = {}
    for i in (0, 2, 3, 1, 4):
        text, options, key = prompts[i]
        node = nodes[i]
        questions[i] = insert(DiagnosticQuestion(
            quiz_id=quiz, created_at=when, node_id=node.id, question_text=text, options_json=options,
            question_type="MCQ" if options else "SOCRATIC_OPEN", correct_answer=key, explanation=node.summary,
            probe_for_question_id=questions[2].id if i == 1 else None,
            probe_reason="Kiểm tra thứ tự FIFO." if i == 1 else None))
    for i, answer, score in [(0, "A", 100), (2, "A", 0), (1, "A", 0), (3, "Thêm vào đỉnh.", 60)]:
        insert(QuizAttempt(node_id=nodes[i].id, question_id=questions[i].id, user_answer=answer,
                           score=score, is_correct=score == 100, timestamp=when, ai_feedback=nodes[i].summary,
                           root_cause_node_id=nodes[1].id if i == 2 else None,
                           mistake_analysis="Nhầm FIFO với LIFO." if i == 2 else None))
    steps = []
    for i, analogy, example in [
        (1, "Giống xếp hàng mua vé, người đến trước được phục vụ trước.", "Chồng đĩa dùng LIFO."),
        (2, "Sóng lan từ tâm ra từng vòng như BFS đi từng tầng.", "DFS có thể đi sâu trước khi hết tầng."),
        (3, "Đĩa đặt lên trên cùng được lấy ra đầu tiên.", "Hàng chờ in thường xử lý theo FIFO."),
    ]:
        node = nodes[i]
        text, options, key = prompts[i] if i != 3 else ("Push 1 rồi 3. Pop trả gì?", ["1", "3", "0", "4"], "B")
        drill = dict(question_text=text, options_json=options, correct_answer=key, explanation=node.summary)
        steps.append(dict(node_id=node.id, title=node.title, mastery_score=node.mastery_score,
                          mastery_status=node.mastery_status, action="REVIEW", is_root_cause=i == 1,
                          minutes=4 if i == 1 else 3, analogy_explanation=analogy, counter_examples=[example],
                          active_recall_drills=[drill], drill_answers=[None], completed_at=None))
    for done, start in [(True, now - DAY), (False, now)]:
        end = start + timedelta(minutes=10) if done else None
        content = [dict(step, drill_answers=[step["active_recall_drills"][0]["correct_answer"]],
                        completed_at=iso_utc(end)) for step in steps] if done else steps
        insert(StudySession(subject_id=nodes[0].subject_id, duration_minutes=10, created_at=start,
                            is_completed=done, completed_at=end, target_node_ids_json=[s["node_id"] for s in steps],
                            lesson_content_json=dict(version=2, steps=content, reassessment_quiz_ids=[])))


def cards(subject, nodes, now):
    start = now - 9 * DAY
    job = insert(FlashcardGenerationJob(
        subject_id=subject.id, node_ids=[n.id for n in nodes], status="COMPLETED", processed_nodes=len(nodes),
        generated_cards=len(nodes), attempts=1, available_at=start, created_at=start, updated_at=start))
    for i, node in enumerate(nodes):
        card = insert(Flashcard(user_id=subject.user_id, subject_id=subject.id, node_id=node.id,
                                front=f"Nêu đặc điểm của {node.title.lower()}.", back=node.summary,
                                source_type="AUTO_GRAPH", generation_job_id=job.id, is_suspended=i == 4,
                                created_at=start, updated_at=start, next_review_at=start))
        for days, quality in [[(6, 5), (4, 4)], [(3, 2)], [(2, 4)], [(0, 5)], []][i]:
            previous = card.interval_days
            changes = apply_sm2(card.repetitions, previous, card.ease_factor, card.lapses, quality, now - days * DAY)
            for field, value in changes.items():
                setattr(card, field, value)
            insert(FlashcardReview(user_id=subject.user_id, flashcard_id=card.id, quality=quality,
                                   previous_interval_days=previous, new_interval_days=card.interval_days,
                                   repetitions=card.repetitions, ease_factor=card.ease_factor,
                                   reviewed_at=card.last_reviewed_at, next_review_at=card.next_review_at))
    insert(FlashcardReminderSetting(user_id=subject.user_id, enabled=True, reminder_time="20:00",
                                    timezone="Asia/Ho_Chi_Minh", created_at=start, updated_at=start))


def seed(password):
    if db.session.scalar(db.select(User.id).where(db.func.lower(db.func.trim(User.email)) == EMAIL)):
        return False
    now = utc_now()
    user = account(password, now)
    subject, nodes = course(user, now)
    learning(nodes, now)
    cards(subject, nodes, now)
    node = nodes[2]
    chat = insert(TutorConversation(subject_id=subject.id, title="Vì sao BFS dùng hàng đợi?",
                                    mode="EXPLAIN", scope={"node_id": node.id}, created_at=now, updated_at=now))
    insert(TutorMessage(conversation_id=chat.id, role="USER", content=chat.title, sources=[],
                        insufficient_context=False, created_at=now))
    source = dict(kind="CONCEPT", reference_id=node.id, title=node.title, excerpt=node.summary)
    insert(TutorMessage(conversation_id=chat.id, role="ASSISTANT", sources=[source], created_at=now,
                        content="FIFO giúp xử lý hết tầng hiện tại trước khi sang tầng kế tiếp.",
                        insufficient_context=False))
    return True


def main():
    with create_app(log_startup=False).app_context():
        url = db.engine.url
        if (url.host not in {"127.0.0.1", "localhost", "::1"} or url.query
                or url.database != "learngraph_db" or db.engine.name != "postgresql"):
            raise SystemExit("Expected local PostgreSQL learngraph_db.")
        with db.session.begin():
            if db.session.scalar(db.text("SELECT version_num FROM alembic_version")) != "0014_merge_legacy_quiz":
                raise SystemExit("Check the local schema revision.")
            existing = LOGIN_FILE.exists()
            if existing:
                email, password = LOGIN_FILE.read_text(encoding="utf-8").splitlines()
                if email != EMAIL or len(password) < 16:
                    raise SystemExit("Check the local demo login file.")
            else:
                password = secrets.token_urlsafe(16)
            if not seed(password):
                click.echo("Demo email already exists. Skipped.")
                return
            if not existing:
                LOGIN_FILE.parent.mkdir(exist_ok=True)
                with LOGIN_FILE.open("x", encoding="utf-8") as login:
                    login.write(f"{EMAIL}\n{password}\n")
        click.echo(f"Demo created. Local login details in {LOGIN_FILE}")


if __name__ == "__main__":
    main()
