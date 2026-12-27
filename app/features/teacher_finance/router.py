from datetime import date
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.security import get_current_admin, get_current_teacher
from app.database.session import get_db
from .model import TeacherContract, TeacherPayment
from .schemas import ContractInput, PaymentInput
from .service import report, assigned_pairs, save

router = APIRouter(prefix="/api/teacher-finance", tags=["Teacher Finance"])
admin = [Depends(get_current_admin)]


@router.get("", dependencies=admin)
def admin_report(through: date | None = None, db: Session = Depends(get_db)):
    return report(db, through=through)


@router.get("/me")
def my_report(through: date | None = None, db: Session = Depends(get_db),
              current: dict = Depends(get_current_teacher)):
    rows = report(db, teacher_id=int(current["teacher_id"]), through=through)
    for row in rows:
        row.pop("academy")
    return rows


@router.post("/contracts", status_code=201, dependencies=admin)
def contract(data: ContractInput, db: Session = Depends(get_db)):
    if (data.teacher_id, data.course_id) not in assigned_pairs(db, data.teacher_id):
        raise HTTPException(422, "این مدرس به دوره اختصاص ندارد.")
    return save(db, TeacherContract(**data.model_dump()))


@router.post("/payments", status_code=201, dependencies=admin)
def payment(data: PaymentInput, db: Session = Depends(get_db)):
    agreement = db.get(TeacherContract, data.contract_id)
    if not agreement or agreement.kind == "owner":
        raise HTTPException(422, "قرارداد قابل پرداخت نیست.")
    # An advance is recorded as a negative balance for this course only.
    return save(db, TeacherPayment(**data.model_dump(mode="json")))


@router.post("/payments/{payment_id}/reverse", status_code=201, dependencies=admin)
def reverse(payment_id: int, db: Session = Depends(get_db)):
    original = db.get(TeacherPayment, payment_id)
    if not original or original.reversal_of:
        raise HTTPException(422, "پرداخت قابل برگشت نیست.")
    return save(db, TeacherPayment(contract_id=original.contract_id, amount=-original.amount,
        request_id=str(uuid4()), reference=original.reference, note="برگشت پرداخت", reversal_of=original.id))
