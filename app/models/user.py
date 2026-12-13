from app.extensions import db
from app.models.time_types import TIMESTAMP


class User(db.Model):
    __tablename__ = "users"
    __table_args__ = (
        db.CheckConstraint("auth_version >= 0", name="users_auth_version_check"),
        db.Index("uq_users_email_normalized", db.func.lower(db.func.trim(db.column("email"))), unique=True,
                 postgresql_where=db.column("email").isnot(None)),
    )

    id = db.Column(db.Text, primary_key=True)
    full_name = db.Column(db.Text, nullable=False)
    email = db.Column(db.Text, unique=True, nullable=True)
    password_hash = db.Column(db.Text, nullable=True)
    email_verified_at = db.Column(TIMESTAMP, nullable=True)
    auth_version = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    avatar_url = db.Column(db.Text, nullable=True)
    university = db.Column(db.Text, nullable=True)
    major = db.Column(db.Text, nullable=True)
    auth_provider = db.Column(db.Text, nullable=False, default="GUEST", server_default="GUEST")
    created_at = db.Column(TIMESTAMP, nullable=False)

