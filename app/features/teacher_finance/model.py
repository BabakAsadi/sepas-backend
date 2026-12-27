from datetime import datetime, timezone

from sqlalchemy import Column, Integer, ForeignKey, DateTime, String, UniqueConstraint
from app.database.base import Base


class TeacherContract(Base):
    __tablename__ = "teacher_contracts"
    __table_args__ = (UniqueConstraint("teacher_id", "course_id", name="uq_teacher_course_contract"),)

    id = Column(Integer, primary_key=True)
    teacher_id = Column(Integer, ForeignKey("teachers.id"), nullable=False)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False)
    kind = Column(String(16), nullable=False)
    # Percentage contracts store hundredths of a percent. Fixed rates are in toman.
    rate = Column(Integer, nullable=False)


class TeacherPayment(Base):
    __tablename__ = "teacher_payments"

    id = Column(Integer, primary_key=True)
    contract_id = Column(Integer, ForeignKey("teacher_contracts.id"), nullable=False, index=True)
    amount = Column(Integer, nullable=False)
    reference = Column(String(100), nullable=False)
    note = Column(String(300), nullable=False)
    reversal_of = Column(Integer, ForeignKey("teacher_payments.id"), unique=True)
    request_id = Column(String(36), nullable=False, unique=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
