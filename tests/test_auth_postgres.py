"""Run only with TEST_DATABASE_URL pointing at a disposable, freshly initialized PostgreSQL DB."""
from datetime import datetime, timezone
import os
import uuid
import importlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.auth import OtpChallenge
from app.services.email_service import EmailService


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL test URL not set")
def test_fresh_postgres_schema_and_registration(monkeypatch):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "SECRET_KEY": "s" * 40, "JWT_SECRET_KEY": "j" * 40, "OTP_HMAC_KEY": "o" * 40})
    email = f"probe-{uuid.uuid4().hex}@example.com"
    captured = []
    monkeypatch.setattr(EmailService, "send_registration_otp", lambda address, otp, ttl: captured.append(otp))
    try:
        with app.app_context():
            inspector = inspect(db.engine)
            assert {"users", "otp_challenges", "password_reset_grants", "auth_sessions", "auth_rate_limits", "subjects"} <= set(inspector.get_table_names())
            assert {column.name for column in User.__table__.columns}.issubset({column["name"] for column in inspector.get_columns("users")})
            assert {column.name for column in OtpChallenge.__table__.columns}.issubset({column["name"] for column in inspector.get_columns("otp_challenges")})
            timestamps = importlib.import_module("migrations.versions.0002_timestamptz").TIMESTAMPS
            for table, names in timestamps.items():
                columns = {column["name"]: column for column in inspector.get_columns(table)}
                assert all(columns[name]["type"].timezone for name in names)
        with app.test_client() as client:
            response = client.post("/api/v1/auth/register", json={"full_name": "Probe", "email": email.upper(), "password": "a sufficiently long password", "university": "PTIT", "major": "Information Technology"})
            assert response.status_code == 202, response.json
            challenge_id = response.json["data"]["challenge_id"]
            def verify_once():
                with app.test_client() as parallel_client:
                    result = parallel_client.post("/api/v1/auth/register/verify", json={"challenge_id": challenge_id, "otp": captured[0]})
                    return result.status_code, result.json["code"]
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: verify_once(), range(2)))
            assert sorted(status for status, _ in results) == [201, 400], results
            assert client.post("/api/v1/auth/login", json={"email": email, "password": "a sufficiently long password"}).status_code == 200
            with app.app_context():
                user = db.session.execute(db.select(User).where(User.email == email)).scalar_one()
                assert (user.university, user.major) == ("PTIT", "Information Technology")
                assert user.created_at.tzinfo is not None
                assert user.created_at.utcoffset().total_seconds() == 0
        with app.app_context():
            db.session.add(User(id=str(uuid.uuid4()), full_name="Duplicate", email=email.upper(), created_at=datetime(2023, 11, 14, tzinfo=timezone.utc)))
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()
    finally:
        with app.app_context():
            db.session.execute(text("DELETE FROM auth_rate_limits WHERE bucket_key LIKE :prefix"), {"prefix": f"%{email}%"})
            db.session.execute(text("DELETE FROM users WHERE email = :email"), {"email": email})
            db.session.commit()
