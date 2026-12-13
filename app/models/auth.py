from app.extensions import db
from app.models.time_types import TIMESTAMP


class OtpChallenge(db.Model):
    __tablename__ = "otp_challenges"
    __table_args__ = (
        db.CheckConstraint("purpose IN ('REGISTER', 'PASSWORD_RESET')"),
        db.CheckConstraint("delivery_status IN ('PENDING', 'SENT', 'FAILED', 'DUMMY')"),
        db.CheckConstraint("failed_attempts >= 0"),
        db.CheckConstraint("expires_at > created_at"),
        db.CheckConstraint("email = lower(trim(email))"),
        db.Index("idx_otp_email_purpose", "email", "purpose", db.desc("created_at")),
        db.Index("idx_otp_expiry", "expires_at"),
        db.Index("idx_otp_user", "user_id"),
    )
    challenge_id = db.Column(db.Text, primary_key=True)
    email = db.Column(db.Text, nullable=False)
    purpose = db.Column(db.Text, nullable=False)
    user_id = db.Column(db.Text, db.ForeignKey("users.id", ondelete="CASCADE"))
    otp_digest = db.Column(db.Text)
    pending_full_name = db.Column(db.Text)
    pending_password_hash = db.Column(db.Text)
    pending_university = db.Column(db.Text)
    pending_major = db.Column(db.Text)
    created_at = db.Column(TIMESTAMP, nullable=False)
    expires_at = db.Column(TIMESTAMP, nullable=False)
    failed_attempts = db.Column(db.Integer, nullable=False, default=0)
    delivery_status = db.Column(db.Text, nullable=False)
    consumed_at = db.Column(TIMESTAMP)
    revoked_at = db.Column(TIMESTAMP)


class PasswordResetGrant(db.Model):
    __tablename__ = "password_reset_grants"
    __table_args__ = (db.Index("idx_reset_grants_user", "user_id"), db.Index("idx_reset_grants_expiry", "expires_at"))
    token_digest = db.Column(db.Text, primary_key=True)
    user_id = db.Column(db.Text, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    challenge_id = db.Column(db.Text, db.ForeignKey("otp_challenges.challenge_id", ondelete="CASCADE"), unique=True, nullable=False)
    auth_version = db.Column(db.Integer, nullable=False)
    expires_at = db.Column(TIMESTAMP, nullable=False)
    consumed_at = db.Column(TIMESTAMP)
    revoked_at = db.Column(TIMESTAMP)


class AuthSession(db.Model):
    __tablename__ = "auth_sessions"
    __table_args__ = (db.Index("idx_auth_sessions_user", "user_id"), db.Index("idx_auth_sessions_expiry", "expires_at"))
    id = db.Column(db.Text, primary_key=True)
    user_id = db.Column(db.Text, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    refresh_jti = db.Column(db.Text, unique=True, nullable=False)
    auth_version = db.Column(db.Integer, nullable=False)
    expires_at = db.Column(TIMESTAMP, nullable=False)
    revoked_at = db.Column(TIMESTAMP)


class AuthRateLimit(db.Model):
    __tablename__ = "auth_rate_limits"
    __table_args__ = (db.CheckConstraint("attempts >= 0"), db.Index("idx_auth_rate_expiry", "expires_at"))
    bucket_key = db.Column(db.Text, primary_key=True)
    window_start = db.Column(TIMESTAMP, nullable=False)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    expires_at = db.Column(TIMESTAMP, nullable=False)
