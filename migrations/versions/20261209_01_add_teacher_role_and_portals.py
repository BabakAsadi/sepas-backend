"""add teacher role binding and role consistency constraint

Revision ID: 20261209_01
Revises: 20261113_02
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261209_01"
down_revision: Union[str, Sequence[str], None] = "20261113_02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("ck_users_role", type_="check")
        batch_op.add_column(sa.Column("teacher_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_users_teacher_id_teachers",
            "teachers",
            ["teacher_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index("ix_users_teacher_id", ["teacher_id"], unique=True)
        batch_op.create_check_constraint(
            "ck_users_role",
            "role IN ('admin', 'teacher', 'student')",
        )
        batch_op.create_check_constraint(
            "ck_users_role_binding",
            "(role = 'admin' AND student_id IS NULL AND teacher_id IS NULL) OR "
            "(role = 'student' AND student_id IS NOT NULL AND teacher_id IS NULL) OR "
            "(role = 'teacher' AND teacher_id IS NOT NULL AND student_id IS NULL)",
        )


def downgrade() -> None:
    bind = op.get_bind()
    teacher_accounts = bind.execute(
        sa.text("SELECT COUNT(*) FROM users WHERE role = 'teacher'")
    ).scalar_one()
    if teacher_accounts:
        raise RuntimeError(
            "Cannot downgrade while teacher accounts exist. Reassign or remove them first."
        )

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("ck_users_role_binding", type_="check")
        batch_op.drop_constraint("ck_users_role", type_="check")
        batch_op.drop_index("ix_users_teacher_id")
        batch_op.drop_constraint("fk_users_teacher_id_teachers", type_="foreignkey")
        batch_op.drop_column("teacher_id")
        batch_op.create_check_constraint("ck_users_role", "role IN ('admin', 'student')")
