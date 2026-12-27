"""One contract per teacher and course, with a payment ledger."""
from alembic import op
import sqlalchemy as sa

revision = "20261227_01"
down_revision = "20261209_01"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("teacher_contracts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("teacher_id", sa.Integer, sa.ForeignKey("teachers.id"), nullable=False),
        sa.Column("course_id", sa.Integer, sa.ForeignKey("courses.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("rate", sa.Integer, nullable=False),
        sa.UniqueConstraint("teacher_id", "course_id", name="uq_teacher_course_contract"))
    op.create_table("teacher_payments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("contract_id", sa.Integer, sa.ForeignKey("teacher_contracts.id"), nullable=False),
        sa.Column("amount", sa.Integer, nullable=False),
        sa.Column("reference", sa.String(100), nullable=False),
        sa.Column("note", sa.String(300), nullable=False),
        sa.Column("reversal_of", sa.Integer, sa.ForeignKey("teacher_payments.id"), unique=True),
        sa.Column("request_id", sa.String(36), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime, nullable=False))
    op.create_index("ix_teacher_payments_contract_id", "teacher_payments", ["contract_id"])


def downgrade():
    op.drop_table("teacher_payments")
    op.drop_table("teacher_contracts")
