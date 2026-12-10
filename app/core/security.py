from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.features.auth.model import User

from app.features.auth.service import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user_payload(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> dict:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="احراز هویت الزامی است",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(credentials.credentials)
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="حساب کاربری فعال نیست",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if (
        user.role != payload.get("role")
        or user.student_id != payload.get("student_id")
        or user.teacher_id != payload.get("teacher_id")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="اطلاعات دسترسی توکن با حساب کاربری مطابقت ندارد",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


def get_current_admin(user: dict = Depends(get_current_user_payload)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="دسترسی مدیر الزامی است",
        )
    return user


def get_current_teacher(user: dict = Depends(get_current_user_payload)) -> dict:
    if user.get("role") != "teacher" or not user.get("teacher_id"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="دسترسی معلم الزامی است")
    return user


def get_current_student(user: dict = Depends(get_current_user_payload)) -> dict:
    if user.get("role") != "student" or not user.get("student_id"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="دسترسی دانش‌آموز الزامی است")
    return user
