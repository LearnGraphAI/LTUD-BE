import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta
from math import ceil

from flask import current_app
from flask_jwt_extended import create_access_token, create_refresh_token, decode_token
from sqlalchemy import select, text, or_, and_
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models.user import User
from app.models.auth import OtpChallenge, PasswordResetGrant, AuthSession, AuthRateLimit
from app.repositories.auth_repository import AuthRepository
from app.services.email_service import EmailService, EmailDeliveryError
from app.schemas.user_schema import serialize_user
from app.utils.datetime_utils import utc_now


DUMMY_HASH = generate_password_hash("a nonmatching dummy password", method="scrypt")


class AuthError(Exception):
    def __init__(self, code, status=400, message=None, retry_after=None):
        self.code, self.status, self.retry_after = code, status, retry_after
        super().__init__(message or code.replace("_", " ").capitalize())


def setting(name):
    return current_app.config[name]


def require_secrets():
    if current_app.config.get("TESTING"):
        return
    invalid = []
    for key in ("SECRET_KEY", "JWT_SECRET_KEY", "OTP_HMAC_KEY"):
        value = str(current_app.config.get(key) or "")
        if len(value) < 32 or value.startswith(("REPLACE", "learngraph-")):
            invalid.append(key)
    if invalid:
        raise AuthError("SERVICE_UNAVAILABLE", 503, "Authentication is not configured")


def otp_digest(challenge_id, purpose, otp):
    payload = f"{len(challenge_id)}:{challenge_id}{len(purpose)}:{purpose}{otp}"
    return hmac.new(setting("OTP_HMAC_KEY").encode(), payload.encode(), hashlib.sha256).hexdigest()


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _rate(key, limit, window_seconds):
    now = utc_now()
    if db.engine.dialect.name == "postgresql":
        db.session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": key})
    bucket = AuthRepository.rate_bucket(key)
    if bucket is None:
        bucket = AuthRateLimit(bucket_key=key, window_start=now, attempts=0, expires_at=now + timedelta(seconds=window_seconds))
        db.session.add(bucket)
    if bucket.expires_at <= now:
        bucket.window_start, bucket.expires_at, bucket.attempts = now, now + timedelta(seconds=window_seconds), 0
    if bucket.attempts >= limit:
        retry = max(1, ceil((bucket.expires_at - now).total_seconds()))
        db.session.commit()
        raise AuthError("RATE_LIMITED", 429, retry_after=retry)
    bucket.attempts += 1
    db.session.commit()


def limit_diagnostics(actor_id: str, action: str, hourly_limit: int) -> None:
    """Consume a separate quota before AI work, with no pending application writes."""
    _rate(f"diagnostic:{action}:{actor_id}", hourly_limit, 3600)


def _limit(kind, email, purpose, ip, email_max, ip_max, window=3600):
    _rate(f"{kind}:email:{purpose}:{email}", email_max, window)
    _rate(f"{kind}:ip:{purpose}:{ip}", ip_max, window)


def _issued(challenge):
    ttl = setting("OTP_TTL_SECONDS")
    return {"challenge_id": challenge.challenge_id, "expires_in": ttl, "resend_after": setting("OTP_RESEND_COOLDOWN_SECONDS")}


def _challenge(email, purpose, user_id=None, name=None, password_hash=None, dummy=False,
               university=None, major=None):
    issued = utc_now()
    challenge_id = secrets.token_urlsafe(32)
    otp = f"{secrets.randbelow(1000000):06d}"
    challenge = OtpChallenge(challenge_id=challenge_id, email=email, purpose=purpose, user_id=user_id,
                             otp_digest=otp_digest(challenge_id, purpose, otp) if not dummy else None,
                             pending_full_name=name, pending_password_hash=password_hash,
                             pending_university=university, pending_major=major,
                             created_at=issued, expires_at=issued + timedelta(seconds=setting("OTP_TTL_SECONDS")),
                             delivery_status="DUMMY" if dummy else "PENDING")
    db.session.add(challenge)
    db.session.commit()
    return challenge, otp


def _deliver(challenge, otp, generic=False):
    try:
        if challenge.purpose == "REGISTER":
            EmailService.send_registration_otp(challenge.email, otp, setting("OTP_TTL_SECONDS"))
        else:
            EmailService.send_password_reset_otp(challenge.email, otp, setting("OTP_TTL_SECONDS"))
    except EmailDeliveryError:
        challenge.delivery_status = "FAILED"
        challenge.pending_password_hash = None
        db.session.commit()
        if not generic:
            raise AuthError("EMAIL_SERVICE_UNAVAILABLE", 503, "Email service unavailable")
        return False
    challenge.delivery_status = "SENT"
    if challenge.purpose == "PASSWORD_RESET" and challenge.user_id:
        for old in db.session.execute(select(OtpChallenge).where(OtpChallenge.user_id == challenge.user_id,
                  OtpChallenge.purpose == "PASSWORD_RESET", OtpChallenge.challenge_id != challenge.challenge_id,
                  or_(OtpChallenge.created_at < challenge.created_at,
                      and_(OtpChallenge.created_at == challenge.created_at, OtpChallenge.challenge_id < challenge.challenge_id)),
                  OtpChallenge.consumed_at.is_(None), OtpChallenge.revoked_at.is_(None))).scalars():
            old.revoked_at = utc_now()
    db.session.commit()
    return True


class AuthService:
    @staticmethod
    def register(data, ip):
        require_secrets()
        email = data["email"]
        _limit("otp_request", email, "REGISTER", ip, setting("OTP_MAX_REQUESTS_PER_EMAIL_HOUR"), setting("OTP_MAX_REQUESTS_PER_IP_HOUR"))
        if AuthRepository.user_by_email(email):
            raise AuthError("EMAIL_ALREADY_EXISTS", 409)
        password_hash = generate_password_hash(data["password"], method="scrypt")
        challenge, otp = _challenge(email, "REGISTER", name=data["full_name"], password_hash=password_hash,
                                    university=data["university"], major=data["major"])
        _deliver(challenge, otp)
        return _issued(challenge)

    @staticmethod
    def forgot(data, ip):
        require_secrets()
        email = data["email"]
        _limit("otp_request", email, "PASSWORD_RESET", ip, setting("OTP_MAX_REQUESTS_PER_EMAIL_HOUR"), setting("OTP_MAX_REQUESTS_PER_IP_HOUR"))
        user = AuthRepository.user_by_email(email)
        if not (user and user.auth_provider == "EMAIL" and user.email_verified_at and user.password_hash):
            raise AuthError("USER_NOT_FOUND", 404, "Email is not registered")
        challenge, otp = _challenge(email, "PASSWORD_RESET", user_id=user.id)
        _deliver(challenge, otp, generic=True)
        return _issued(challenge)

    @staticmethod
    def resend(challenge_id, ip):
        require_secrets()
        old = AuthRepository.challenge(challenge_id)
        if old is None or old.revoked_at or old.consumed_at or old.delivery_status not in ("SENT", "DUMMY", "FAILED"):
            raise AuthError("OTP_INVALID")
        if old.delivery_status == "FAILED" and old.purpose != "PASSWORD_RESET":
            raise AuthError("OTP_INVALID")
        now = utc_now()
        if old.expires_at <= now:
            raise AuthError("OTP_EXPIRED")
        cooldown = timedelta(seconds=setting("OTP_RESEND_COOLDOWN_SECONDS"))
        if now < old.created_at + cooldown:
            raise AuthError("RATE_LIMITED", 429, retry_after=max(1, ceil((old.created_at + cooldown - now).total_seconds())))
        _limit("otp_request", old.email, old.purpose, ip, setting("OTP_MAX_REQUESTS_PER_EMAIL_HOUR"), setting("OTP_MAX_REQUESTS_PER_IP_HOUR"))
        old = AuthRepository.challenge(challenge_id, lock=True)
        if old.revoked_at or old.consumed_at or old.expires_at <= utc_now():
            raise AuthError("OTP_INVALID")
        old.revoked_at = utc_now()
        db.session.commit()
        dummy = old.delivery_status in ("DUMMY", "FAILED")
        new, otp = _challenge(old.email, old.purpose, None if dummy else old.user_id,
                              old.pending_full_name, old.pending_password_hash, dummy=dummy,
                              university=old.pending_university, major=old.pending_major)
        try:
            if new.delivery_status != "DUMMY":
                _deliver(new, otp, generic=old.purpose == "PASSWORD_RESET")
        except AuthError:
            old.revoked_at = None
            db.session.commit()
            raise
        if new.delivery_status in ("SENT", "DUMMY"):
            old.pending_password_hash = None
            db.session.commit()
        else:
            old.revoked_at = None
            db.session.commit()
        return _issued(new)

    @staticmethod
    def verify(challenge_id, otp, purpose, ip):
        require_secrets()
        challenge = AuthRepository.challenge(challenge_id, lock=True)
        email = challenge.email if challenge else f"unknown:{challenge_id[:32]}"
        _limit("otp_verify", email, purpose, ip, setting("OTP_MAX_VERIFY_PER_EMAIL_HOUR"), setting("OTP_MAX_VERIFY_PER_IP_HOUR"))
        challenge = AuthRepository.challenge(challenge_id, lock=True)
        if not challenge or challenge.purpose != purpose:
            raise AuthError("OTP_INVALID")
        now = utc_now()
        if challenge.expires_at <= now:
            raise AuthError("OTP_EXPIRED")
        if challenge.consumed_at:
            raise AuthError("OTP_ALREADY_USED")
        if challenge.revoked_at or challenge.delivery_status not in ("SENT", "DUMMY", "FAILED"):
            raise AuthError("OTP_INVALID")
        if challenge.failed_attempts >= setting("OTP_MAX_ATTEMPTS"):
            raise AuthError("OTP_ATTEMPTS_EXCEEDED", 429)
        if challenge.delivery_status != "SENT" or not hmac.compare_digest(challenge.otp_digest or "", otp_digest(challenge_id, purpose, otp)):
            challenge.failed_attempts += 1
            exhausted = challenge.failed_attempts >= setting("OTP_MAX_ATTEMPTS")
            db.session.commit()
            raise AuthError("OTP_ATTEMPTS_EXCEEDED" if exhausted else "OTP_INVALID", 429 if exhausted else 400)
        if purpose == "REGISTER":
            if AuthRepository.user_by_email(challenge.email):
                raise AuthError("EMAIL_ALREADY_EXISTS", 409)
            user = User(id=str(uuid.uuid4()), full_name=challenge.pending_full_name, email=challenge.email,
                        password_hash=challenge.pending_password_hash, email_verified_at=now,
                        university=challenge.pending_university, major=challenge.pending_major,
                        auth_provider="EMAIL", created_at=now)
            db.session.add(user)
            challenge.pending_password_hash = None
            challenge.consumed_at = now
            try:
                db.session.commit()
            except IntegrityError as exc:
                db.session.rollback()
                raise AuthError("EMAIL_ALREADY_EXISTS", 409) from exc
            return {"user": serialize_user(user)}
        user = db.session.get(User, challenge.user_id) if challenge.user_id else None
        if not user or user.auth_provider != "EMAIL" or not user.email_verified_at:
            raise AuthError("OTP_INVALID")
        token = secrets.token_urlsafe(32)
        db.session.add(PasswordResetGrant(token_digest=token_digest(token), user_id=user.id,
                       challenge_id=challenge_id, auth_version=user.auth_version,
                       expires_at=now + timedelta(seconds=setting("PASSWORD_RESET_TOKEN_TTL_SECONDS"))))
        challenge.consumed_at = now
        db.session.commit()
        return {"reset_token": token, "expires_in": setting("PASSWORD_RESET_TOKEN_TTL_SECONDS")}

    @staticmethod
    def reset(token, password):
        require_secrets()
        grant = AuthRepository.grant(token_digest(token), lock=True)
        now = utc_now()
        if not grant or grant.consumed_at or grant.revoked_at or grant.expires_at <= now:
            raise AuthError("RESET_TOKEN_INVALID")
        user = db.session.get(User, grant.user_id)
        if not user or user.auth_version != grant.auth_version or user.auth_provider != "EMAIL":
            raise AuthError("RESET_TOKEN_INVALID")
        user.password_hash = generate_password_hash(password, method="scrypt")
        user.auth_version += 1
        grant.consumed_at = now
        for row in db.session.execute(select(PasswordResetGrant).where(PasswordResetGrant.user_id == user.id,
                PasswordResetGrant.consumed_at.is_(None), PasswordResetGrant.revoked_at.is_(None))).scalars():
            row.revoked_at = now
        for row in db.session.execute(select(OtpChallenge).where(OtpChallenge.user_id == user.id,
                OtpChallenge.purpose == "PASSWORD_RESET", OtpChallenge.consumed_at.is_(None),
                OtpChallenge.revoked_at.is_(None))).scalars():
            row.revoked_at = now
        db.session.commit()
        try:
            EmailService.send_password_changed_notice(user.email)
        except EmailDeliveryError:
            current_app.logger.warning("Password change notification could not be delivered")

    @staticmethod
    def login(email, password, ip):
        require_secrets()
        user = AuthRepository.user_by_email(email)
        valid = bool(user and user.auth_provider == "EMAIL" and user.email_verified_at and user.password_hash)
        if not check_password_hash(user.password_hash if valid else DUMMY_HASH, password) or not valid:
            _limit("login_fail", email, "LOGIN", ip, setting("LOGIN_MAX_PER_EMAIL_15_MIN"), setting("LOGIN_MAX_PER_IP_15_MIN"), 900)
            raise AuthError("INVALID_CREDENTIALS", 401)
        sid = secrets.token_urlsafe(32)
        claims = {"sid": sid, "av": user.auth_version}
        access = create_access_token(identity=user.id, additional_claims=claims)
        refresh = create_refresh_token(identity=user.id, additional_claims=claims)
        db.session.add(AuthSession(id=sid, user_id=user.id, refresh_jti=decode_token(refresh)["jti"],
                                  auth_version=user.auth_version,
                                  expires_at=utc_now() + timedelta(seconds=setting("JWT_REFRESH_TOKEN_EXPIRES_SECONDS"))))
        db.session.commit()
        return {"user": serialize_user(user), **_tokens(access, refresh)}

    @staticmethod
    def refresh(claims):
        session = AuthRepository.session(claims["sid"], lock=True)
        if not session or session.revoked_at:
            raise AuthError("TOKEN_REVOKED", 401)
        if session.refresh_jti != claims["jti"]:
            session.revoked_at = utc_now()
            db.session.commit()
            raise AuthError("TOKEN_REVOKED", 401)
        new_claims = {"sid": session.id, "av": session.auth_version}
        access = create_access_token(identity=session.user_id, additional_claims=new_claims)
        refresh = create_refresh_token(identity=session.user_id, additional_claims=new_claims)
        session.refresh_jti = decode_token(refresh)["jti"]
        session.expires_at = utc_now() + timedelta(seconds=setting("JWT_REFRESH_TOKEN_EXPIRES_SECONDS"))
        db.session.commit()
        return _tokens(access, refresh)

    @staticmethod
    def logout(claims):
        session = AuthRepository.session(claims["sid"], lock=True)
        if session:
            session.revoked_at = utc_now()
            db.session.commit()

    @staticmethod
    def me(user_id):
        user = db.session.get(User, user_id)
        if user is None:
            raise AuthError("TOKEN_REVOKED", 401)
        return {"user": serialize_user(user)}


def _tokens(access, refresh):
    return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer",
            "expires_in": setting("JWT_ACCESS_TOKEN_EXPIRES_SECONDS"),
            "refresh_expires_in": setting("JWT_REFRESH_TOKEN_EXPIRES_SECONDS")}
