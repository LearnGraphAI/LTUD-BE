import pytest
from datetime import datetime, timedelta, timezone
from flask_jwt_extended import create_access_token, decode_token
from app.utils.datetime_utils import parse_iso_utc
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.auth import OtpChallenge, AuthSession
from app.services import auth_service
from app.services.email_service import EmailService, EmailDeliveryError


@pytest.fixture
def auth(tmp_path, monkeypatch):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'auth.db').as_posix()}",
                      "SECRET_KEY": "s" * 40, "JWT_SECRET_KEY": "j" * 40, "OTP_HMAC_KEY": "o" * 40,
                      "OTP_RESEND_COOLDOWN_SECONDS": 60})
    with app.app_context():
        db.create_all()
    delivered = []
    monkeypatch.setattr(EmailService, "send_registration_otp", lambda email, otp, ttl: delivered.append(("REGISTER", email, otp)))
    monkeypatch.setattr(EmailService, "send_password_reset_otp", lambda email, otp, ttl: delivered.append(("RESET", email, otp)))
    monkeypatch.setattr(EmailService, "send_password_changed_notice", lambda email: None)
    clock = [datetime.now(timezone.utc)]
    monkeypatch.setattr(auth_service, "utc_now", lambda: clock[0])
    with app.test_client() as client:
        yield client, delivered, clock, app
    with app.app_context():
        db.drop_all()


def register(client, delivered, email="A@Example.com"):
    response = client.post("/api/v1/auth/register", json={"full_name": "A User", "email": email,
                                                       "password": "a sufficiently long password"})
    assert response.status_code == 202, response.json
    return response.json["data"]["challenge_id"], delivered[-1][2]


def account(client, delivered):
    challenge, otp = register(client, delivered)
    response = client.post("/api/v1/auth/register/verify", json={"challenge_id": challenge, "otp": otp})
    assert response.status_code == 201, response.json
    return response.json["data"]["user"]


def login(client):
    response = client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "a sufficiently long password"})
    assert response.status_code == 200, response.json
    return response.json["data"]


def test_registration_login_session_and_reset(auth):
    client, delivered, clock, app = auth
    challenge, otp = register(client, delivered)
    with app.app_context():
        assert User.query.count() == 0
        assert OtpChallenge.query.first().pending_password_hash != "a sufficiently long password"
    invalid = client.post("/api/v1/auth/register/verify", json={"challenge_id": challenge, "otp": "000000" if otp != "000000" else "111111"})
    assert invalid.json["code"] == "OTP_INVALID"
    created = client.post("/api/v1/auth/register/verify", json={"challenge_id": challenge, "otp": otp})
    assert created.status_code == 201
    user = created.json["data"]["user"]
    assert user["email"] == "a@example.com"
    assert set(user) == {"id", "full_name", "email", "avatar_url", "university", "major", "auth_provider", "created_at"}
    assert parse_iso_utc(user["created_at"]).tzinfo == timezone.utc
    assert client.post("/api/v1/auth/register/verify", json={"challenge_id": challenge, "otp": otp}).json["code"] == "OTP_ALREADY_USED"
    assert client.post("/api/v1/auth/register", json={"full_name": "A", "email": "a@EXAMPLE.COM", "password": "a sufficiently long password"}).json["code"] == "EMAIL_ALREADY_EXISTS"
    assert client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "wrong"}).json["code"] == "INVALID_CREDENTIALS"
    tokens = login(client)
    with app.app_context():
        claims = decode_token(tokens["access_token"])
    assert isinstance(claims["iat"], int)
    assert isinstance(claims["exp"], int)
    assert claims["exp"] > claims["iat"]
    access = {"Authorization": "Bearer " + tokens["access_token"]}
    refresh = {"Authorization": "Bearer " + tokens["refresh_token"]}
    assert client.get(f"/api/v1/users/{user['id']}").status_code == 401
    assert client.get(f"/api/v1/users/{user['id']}", headers=access).status_code == 200
    assert client.patch(f"/api/v1/users/{user['id']}", json={"email": "hijack@example.com"}, headers=access).status_code == 422
    other_challenge, other_otp = register(client, delivered, "other@example.com")
    other_user = client.post("/api/v1/auth/register/verify", json={"challenge_id": other_challenge, "otp": other_otp})
    assert other_user.status_code == 201
    other_login = client.post("/api/v1/auth/login", json={"email": "other@example.com", "password": "a sufficiently long password"})
    other_access = {"Authorization": "Bearer " + other_login.json["data"]["access_token"]}
    assert client.get(f"/api/v1/users/{user['id']}", headers=other_access).status_code == 403
    assert client.delete(f"/api/v1/users/{user['id']}", headers=other_access).status_code == 403
    assert client.post("/api/v1/auth/logout", headers=other_access).json["code"] == "LOGOUT_SUCCESS"
    assert client.get("/api/v1/auth/me", headers=other_access).json["code"] == "TOKEN_REVOKED"
    assert client.get("/api/v1/auth/me", headers=access).json["data"]["user"]["id"] == user["id"]
    assert client.get("/api/v1/auth/me", headers=refresh).status_code == 401
    assert client.post("/api/v1/auth/refresh", headers=access).status_code == 401
    rotated = client.post("/api/v1/auth/refresh", headers=refresh)
    assert rotated.status_code == 200
    assert client.post("/api/v1/auth/refresh", headers=refresh).json["code"] == "TOKEN_REVOKED"
    assert client.get("/api/v1/auth/me", headers=access).json["code"] == "TOKEN_REVOKED"
    tokens = login(client)
    access = {"Authorization": "Bearer " + tokens["access_token"]}
    forgot = client.post("/api/v1/auth/password/forgot", json={"email": " A@Example.com "})
    assert forgot.status_code == 202
    first_recovery_otp = delivered[-1][2]
    clock[0] += timedelta(milliseconds=1)
    newer = client.post("/api/v1/auth/password/forgot", json={"email": "a@example.com"})
    assert newer.status_code == 202
    assert client.post("/api/v1/auth/password/verify", json={"challenge_id": forgot.json["data"]["challenge_id"], "otp": first_recovery_otp}).json["code"] == "OTP_INVALID"
    forgot = newer
    grant = client.post("/api/v1/auth/password/verify", json={"challenge_id": forgot.json["data"]["challenge_id"], "otp": delivered[-1][2]})
    assert grant.status_code == 200
    reset_token = grant.json["data"]["reset_token"]
    reset = client.post("/api/v1/auth/password/reset", json={"reset_token": reset_token, "new_password": "another sufficiently long password"})
    assert reset.status_code == 200
    assert client.post("/api/v1/auth/password/reset", json={"reset_token": reset_token, "new_password": "another sufficiently long password"}).json["code"] == "RESET_TOKEN_INVALID"
    assert client.get("/api/v1/auth/me", headers=access).json["code"] == "TOKEN_REVOKED"
    assert client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "a sufficiently long password"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "another sufficiently long password"}).status_code == 200


def test_resend_expiry_limits_and_delivery_failure(auth, monkeypatch):
    client, delivered, clock, app = auth
    challenge, otp = register(client, delivered)
    cooldown = client.post("/api/v1/auth/otp/resend", json={"challenge_id": challenge})
    assert cooldown.status_code == 429 and cooldown.headers["Retry-After"]
    clock[0] += timedelta(milliseconds=61000)
    resent = client.post("/api/v1/auth/otp/resend", json={"challenge_id": challenge})
    assert resent.status_code == 202
    new_id = resent.json["data"]["challenge_id"]
    assert client.post("/api/v1/auth/register/verify", json={"challenge_id": challenge, "otp": otp}).json["code"] == "OTP_INVALID"
    for attempt in range(5):
        response = client.post("/api/v1/auth/register/verify", json={"challenge_id": new_id, "otp": "999999" if delivered[-1][2] != "999999" else "888888"})
    assert response.status_code == 429 and response.json["code"] == "OTP_ATTEMPTS_EXCEEDED"
    clock[0] += timedelta(milliseconds=301000)
    assert client.post("/api/v1/auth/register/verify", json={"challenge_id": new_id, "otp": delivered[-1][2]}).json["code"] == "OTP_EXPIRED"
    monkeypatch.setattr(EmailService, "send_registration_otp", lambda *args: (_ for _ in ()).throw(EmailDeliveryError()))
    failed = client.post("/api/v1/auth/register", json={"full_name": "B", "email": "b@example.com", "password": "a sufficiently long password"})
    assert failed.status_code == 503
    with app.app_context():
        assert OtpChallenge.query.filter_by(email="b@example.com").one().delivery_status == "FAILED"


def test_exact_otp_and_rate_window_expiry(auth):
    client, delivered, clock, app = auth
    challenge, otp = register(client, delivered)
    with app.app_context():
        auth_service._rate("exact-window", 1, 60)
        with pytest.raises(auth_service.AuthError) as limited:
            auth_service._rate("exact-window", 1, 60)
        assert limited.value.retry_after == 60
    clock[0] += timedelta(seconds=60)
    with app.app_context():
        auth_service._rate("exact-window", 1, 60)
    clock[0] += timedelta(seconds=240)
    assert client.post("/api/v1/auth/register/verify", json={"challenge_id": challenge, "otp": otp}).json["code"] == "OTP_EXPIRED"


def test_database_auth_session_expiry_revokes_access(auth):
    client, delivered, _clock, app = auth
    account(client, delivered)
    tokens = login(client)
    access = {"Authorization": "Bearer " + tokens["access_token"]}
    assert client.get("/api/v1/auth/me", headers=access).status_code == 200
    with app.app_context():
        session = AuthSession.query.one()
        session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.session.commit()
    assert client.get("/api/v1/auth/me", headers=access).json["code"] == "TOKEN_REVOKED"


def test_validation_and_guest_rejection(auth):
    client, delivered, _, app = auth
    assert client.post("/api/v1/auth/register", data="{", content_type="application/json").json["code"] == "INVALID_REQUEST"
    assert client.post("/api/v1/auth/register", json={"email": "a@example.com", "full_name": "A", "password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/register/verify", json={"challenge_id": "x", "otp": "12345"}).status_code == 422
    assert client.get("/api/v1/auth/me").json["code"] == "UNAUTHORIZED"
    client.post("/api/v1/users", json={"id": "guest", "full_name": "Guest"})
    with app.app_context():
        user = db.session.get(User, "guest")
        user.email = "guest@example.com"
        db.session.commit()
    assert client.post("/api/v1/auth/login", json={"email": "guest@example.com", "password": "anything"}).json["code"] == "INVALID_CREDENTIALS"


def test_leading_zero_purpose_and_expired_jwt(auth, monkeypatch):
    client, delivered, clock, app = auth
    monkeypatch.setattr(auth_service.secrets, "randbelow", lambda maximum: 12345)
    challenge, otp = register(client, delivered)
    assert otp == "012345"
    assert client.post("/api/v1/auth/password/verify", json={"challenge_id": challenge, "otp": otp}).json["code"] == "OTP_INVALID"
    assert client.post("/api/v1/auth/register/verify", json={"challenge_id": challenge, "otp": otp}).status_code == 201
    with app.app_context():
        expired = create_access_token(identity="irrelevant", expires_delta=timedelta(seconds=-1))
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + expired}).json["code"] == "TOKEN_EXPIRED"


@pytest.mark.parametrize("registration_pending", [False, True])
def test_recovery_rejects_email_without_verified_account(auth, registration_pending):
    client, delivered, _, app = auth
    if registration_pending:
        register(client, delivered, "nobody@example.com")
    response = client.post("/api/v1/auth/password/forgot", json={"email": " Nobody@Example.com "})
    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json == {
        "success": False,
        "code": "USER_NOT_FOUND",
        "message": "Email is not registered",
        "data": None,
        "errors": None,
        "meta": None,
    }
    assert all(purpose != "RESET" for purpose, _, _ in delivered)
    with app.app_context():
        assert OtpChallenge.query.filter_by(purpose="PASSWORD_RESET").count() == 0


def test_recovery_rate_limits_unregistered_email(auth):
    client, _, _, app = auth
    app.config["OTP_MAX_REQUESTS_PER_EMAIL_HOUR"] = 1
    response = client.post("/api/v1/auth/password/forgot", json={"email": "nobody@example.com"})
    assert response.status_code == 404
    retry = client.post("/api/v1/auth/password/forgot", json={"email": " NOBODY@EXAMPLE.COM "})
    assert retry.status_code == 429
    assert retry.json["code"] == "RATE_LIMITED"
    assert int(retry.headers["Retry-After"]) > 0


def test_recovery_delivery_failure_keeps_accepted_response(auth, monkeypatch):
    client, delivered, clock, app = auth
    account(client, delivered)
    def fail(*args):
        raise EmailDeliveryError()
    monkeypatch.setattr(EmailService, "send_password_reset_otp", fail)
    real = client.post("/api/v1/auth/password/forgot", json={"email": "a@example.com"})
    assert real.status_code == 202
    assert real.json["code"] == "PASSWORD_RESET_REQUESTED"
    clock[0] += timedelta(milliseconds=61000)
    assert client.post("/api/v1/auth/otp/resend", json={"challenge_id": real.json["data"]["challenge_id"]}).status_code == 202


def test_reset_grant_expiry(auth):
    client, delivered, clock, app = auth
    account(client, delivered)
    forgot = client.post("/api/v1/auth/password/forgot", json={"email": "a@example.com"})
    verified = client.post("/api/v1/auth/password/verify", json={"challenge_id": forgot.json["data"]["challenge_id"], "otp": delivered[-1][2]})
    assert verified.status_code == 200
    clock[0] += timedelta(milliseconds=601000)
    response = client.post("/api/v1/auth/password/reset", json={"reset_token": verified.json["data"]["reset_token"], "new_password": "another sufficiently long password"})
    assert response.json["code"] == "RESET_TOKEN_INVALID"


def test_registration_profile_persists_after_resend(auth):
    client, delivered, clock, app = auth
    payload = {"full_name": "Nguyen Van A", "email": " STUDENT@Example.com ",
               "password": "Example123", "university": "  Đại học Bách khoa  ",
               "major": "  Công nghệ thông tin  "}
    sent = client.post("/api/v1/auth/register", json=payload)
    assert sent.status_code == 202
    original_id = sent.json["data"]["challenge_id"]
    with app.app_context():
        assert User.query.count() == 0
        original = db.session.get(OtpChallenge, original_id)
        assert original.email == "student@example.com"
        assert original.pending_full_name == payload["full_name"]
        assert original.pending_password_hash != payload["password"]
        assert original.pending_university == "Đại học Bách khoa"
        assert original.pending_major == "Công nghệ thông tin"
    clock[0] += timedelta(milliseconds=61000)
    resent = client.post("/api/v1/auth/otp/resend", json={"challenge_id": original_id})
    assert resent.status_code == 202
    new_id = resent.json["data"]["challenge_id"]
    assert new_id != original_id
    with app.app_context():
        old = db.session.get(OtpChallenge, original_id)
        new = db.session.get(OtpChallenge, new_id)
        assert old.revoked_at is not None
        assert new.pending_full_name == payload["full_name"]
        assert new.pending_password_hash is not None
        assert new.pending_password_hash != payload["password"]
        assert new.pending_university == "Đại học Bách khoa"
        assert new.pending_major == "Công nghệ thông tin"
    assert client.post("/api/v1/auth/register/verify", json={"challenge_id": original_id, "otp": delivered[0][2]}).json["code"] == "OTP_INVALID"
    invalid = client.post("/api/v1/auth/register/verify", json={"challenge_id": new_id, "otp": "999999" if delivered[-1][2] != "999999" else "888888"})
    assert invalid.json["code"] == "OTP_INVALID"
    with app.app_context():
        assert User.query.count() == 0
    overridden = client.post("/api/v1/auth/register/verify", json={"challenge_id": new_id, "otp": delivered[-1][2], "university": "Override"})
    assert overridden.status_code == 422
    created = client.post("/api/v1/auth/register/verify", json={"challenge_id": new_id, "otp": delivered[-1][2]})
    assert created.status_code == 201
    user = created.json["data"]["user"]
    assert (user["university"], user["major"]) == ("Đại học Bách khoa", "Công nghệ thông tin")
    assert client.post("/api/v1/auth/register/verify", json={"challenge_id": new_id, "otp": delivered[-1][2]}).json["code"] == "OTP_ALREADY_USED"
    logged_in = client.post("/api/v1/auth/login", json={"email": "student@example.com", "password": payload["password"]})
    assert logged_in.status_code == 200
    assert logged_in.json["data"]["user"]["university"] == user["university"]
    assert logged_in.json["data"]["user"]["major"] == user["major"]
    access = {"Authorization": "Bearer " + logged_in.json["data"]["access_token"]}
    me = client.get("/api/v1/auth/me", headers=access)
    assert me.json["data"]["user"]["university"] == user["university"]
    assert me.json["data"]["user"]["major"] == user["major"]
    for response in (created, logged_in, me):
        assert not ({"password_hash", "otp_digest", "pending_password_hash"} & set(response.json["data"]["user"]))


def test_registration_optional_profile_validation(auth):
    client, delivered, _, app = auth
    base = {"full_name": "A User", "email": "optional@example.com", "password": "12345678"}
    for field in ("university", "major"):
        for value in (42, True, [], {}):
            response = client.post("/api/v1/auth/register", json={**base, field: value})
            assert response.status_code == 422
            assert field in response.json["errors"]
        response = client.post("/api/v1/auth/register", json={**base, field: "x" * 256})
        assert response.status_code == 422
    assert client.post("/api/v1/auth/register", json={**base, "password": "1234567"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={**base, "password": "x" * 129}).status_code == 422
    sent = client.post("/api/v1/auth/register", json={**base, "university": "   ", "major": None})
    assert sent.status_code == 202
    with app.app_context():
        challenge = db.session.get(OtpChallenge, sent.json["data"]["challenge_id"])
        assert challenge.pending_university is None and challenge.pending_major is None
    created = client.post("/api/v1/auth/register/verify", json={"challenge_id": sent.json["data"]["challenge_id"], "otp": delivered[-1][2]})
    assert created.status_code == 201
    assert created.json["data"]["user"]["university"] is None
    assert created.json["data"]["user"]["major"] is None


def test_password_recovery_resend_has_no_registration_profile(auth):
    client, delivered, clock, app = auth
    account(client, delivered)
    forgot = client.post("/api/v1/auth/password/forgot", json={"email": "a@example.com"})
    clock[0] += timedelta(milliseconds=61000)
    resent = client.post("/api/v1/auth/otp/resend", json={"challenge_id": forgot.json["data"]["challenge_id"]})
    assert resent.status_code == 202
    with app.app_context():
        challenge = db.session.get(OtpChallenge, resent.json["data"]["challenge_id"])
        assert challenge.pending_full_name is None
        assert challenge.pending_password_hash is None
        assert challenge.pending_university is None
        assert challenge.pending_major is None
