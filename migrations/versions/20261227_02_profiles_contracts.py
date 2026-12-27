"""Preserve original payments and bind existing schedules to their contracts."""

import sqlalchemy as sa
from alembic import op

revision = "20261227_02"
down_revision = "20261227_01"


def upgrade():
    for table in ("teachers", "students", "users"):
        op.add_column(table, sa.Column("avatar", sa.String(48)))
    with op.batch_alter_table("teacher_contracts", recreate="always") as batch:
        batch.drop_constraint("uq_teacher_course_contract", type_="unique")
    op.execute(
        "ALTER TABLE course_schedules ADD COLUMN contract_id INTEGER REFERENCES teacher_contracts(id)"
    )
    op.execute("""UPDATE course_schedules SET contract_id=(
        SELECT id FROM teacher_contracts WHERE teacher_id=course_schedules.teacher_id
        AND course_id=course_schedules.course_id)""")
    if op.get_bind().exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Check existing foreign keys before migration")


def downgrade():
    raise RuntimeError(
        "Restore the pre-upgrade backup to avoid losing contract history."
    )
