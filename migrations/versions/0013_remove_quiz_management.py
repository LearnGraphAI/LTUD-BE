"""Record the legacy quiz-management revision found in local databases.

The original migration is unavailable in this repository. The observed schema
at this revision already contains the 0011 tutor practice changes, while the
flashcard flow changes are absent. No schema operations can be inferred safely.
"""

revision = "0013_remove_quiz_management"
down_revision = "0011_tutor_practice"
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
