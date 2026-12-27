"""Move payments to teachers while retaining the original contract references."""

from alembic import op
import sqlalchemy as sa

revision = "20261227_03"
down_revision = "20261227_02"


def upgrade():
    op.add_column("teacher_payments", sa.Column("teacher_id", sa.Integer()))
    op.execute("""UPDATE teacher_payments SET teacher_id=(
        SELECT teacher_id FROM teacher_contracts WHERE id=teacher_payments.contract_id)""")
    with op.batch_alter_table("teacher_payments", recreate="always") as batch:
        batch.alter_column("teacher_id", existing_type=sa.Integer(), nullable=False)
        batch.create_foreign_key(
            "fk_payment_teacher", "teachers", ["teacher_id"], ["id"]
        )
        batch.create_index("ix_teacher_payments_teacher_id", ["teacher_id"])
        batch.alter_column("contract_id", existing_type=sa.Integer(), nullable=True)
    if op.get_bind().exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Invalid payment references")


def downgrade():
    raise RuntimeError(
        "Restore the pre-upgrade backup to preserve unallocated payments."
    )
