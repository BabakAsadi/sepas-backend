from datetime import date
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.security import get_current_admin, get_current_teacher
from app.database.session import get_db
from .model import TeacherContract, TeacherPayment
from .schemas import ContractInput, PaymentInput, TeacherPaymentInput
from .service import report, assigned_pairs, save

router = APIRouter(prefix="/api/teacher-finance", tags=["Teacher Finance"])
admin = [Depends(get_current_admin)]


@router.get("", dependencies=admin)
def admin_report(
    teacher_id: int | None = None,
    through: date | None = None,
    db: Session = Depends(get_db),
):
    return report(db, teacher_id=teacher_id, through=through)


@router.get("/me")
def my_report(
    through: date | None = None,
    db: Session = Depends(get_db),
    current: dict = Depends(get_current_teacher),
):
    rows = report(db, teacher_id=int(current["teacher_id"]), through=through)
    for row in rows:
        row.pop("academy")
    return rows


@router.post("/contracts", status_code=201, dependencies=admin)
def contract(data: ContractInput, db: Session = Depends(get_db)):
    if (data.teacher_id, data.course_id) not in assigned_pairs(db, data.teacher_id):
        raise HTTPException(422, "این مدرس به دوره اختصاص ندارد.")
    from app.features.course_schedules.model import CourseSchedule
    from sqlalchemy import text

    db.execute(text("UPDATE course_schedules SET id=id WHERE 0"))
    pair = dict(teacher_id=data.teacher_id, course_id=data.course_id)
    unassigned = db.query(CourseSchedule).filter_by(**pair, contract_id=None)
    if db.query(TeacherContract).filter_by(**pair).first() and not unassigned.first():
        raise HTTPException(409, "این دوره قرارداد دارد.")
    item = TeacherContract(**data.model_dump())
    db.add(item)
    db.flush()
    unassigned.update({"contract_id": item.id})
    return save(db, item)


@router.post("/contracts/{contract_id}/edit", dependencies=admin)
def edit_contract(contract_id: int, data: ContractInput, db: Session = Depends(get_db)):
    item = db.get(TeacherContract, contract_id)
    if not item or (item.teacher_id, item.course_id) != (
        data.teacher_id,
        data.course_id,
    ):
        raise HTTPException(404, "قرارداد پیدا نشد.")
    item.kind, item.rate = data.kind, data.rate
    return save(db, item)


@router.post("/teachers/{teacher_id}/payments", status_code=201, dependencies=admin)
def teacher_payment(
    teacher_id: int, data: TeacherPaymentInput, db: Session = Depends(get_db)
):
    anchor = (
        db.query(TeacherContract)
        .filter(
            TeacherContract.teacher_id == teacher_id, TeacherContract.kind != "owner"
        )
        .order_by(TeacherContract.id)
        .first()
    )
    if not anchor:
        raise HTTPException(422, "قرارداد قابل پرداخت نیست.")
    return save(
        db, TeacherPayment(teacher_id=teacher_id, **data.model_dump(mode="json"))
    )


@router.post("/payments", status_code=201, dependencies=admin)
def payment(data: PaymentInput, db: Session = Depends(get_db)):
    agreement = db.get(TeacherContract, data.contract_id)
    if not agreement or agreement.kind == "owner":
        raise HTTPException(422, "قرارداد قابل پرداخت نیست.")
    # Compatibility endpoint for previously deployed clients.
    return save(
        db,
        TeacherPayment(teacher_id=agreement.teacher_id, **data.model_dump(mode="json")),
    )


@router.post("/payments/{payment_id}/reverse", status_code=201, dependencies=admin)
def reverse(payment_id: int, db: Session = Depends(get_db)):
    original = db.get(TeacherPayment, payment_id)
    if not original or original.reversal_of:
        raise HTTPException(422, "پرداخت قابل برگشت نیست.")
    return save(
        db,
        TeacherPayment(
            teacher_id=original.teacher_id,
            contract_id=original.contract_id,
            amount=-original.amount,
            request_id=str(uuid4()),
            reference=original.reference,
            note="برگشت پرداخت",
            reversal_of=original.id,
        ),
    )
