"""Keep the current practice exercise beyond the rolling dialogue window."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011_tutor_practice"
down_revision = "0010_tutor"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tutor_conversations", sa.Column("practice_state", JSONB()))
    op.create_check_constraint("ck_tutor_practice_mode", "tutor_conversations",
                               "practice_state IS NULL OR mode = 'PRACTICE'")


def downgrade():
    op.drop_constraint("ck_tutor_practice_mode", "tutor_conversations", type_="check")
    op.drop_column("tutor_conversations", "practice_state")
