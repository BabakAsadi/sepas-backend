import os
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from PIL import Image, ImageOps
from sqlalchemy import text
from app.core.security import get_current_user_payload
from app.database.session import get_db
from app.features.auth.model import User
from app.features.students.model import Student
from app.features.teachers.model import Teacher

router = APIRouter(prefix="/api/photos", tags=["Profiles"])
models = {"teacher": Teacher, "student": Student, "admin": User}
limit = 5 * 1024 * 1024


def directory(role):
    return (
        Path(os.getenv("SEPAS_UPLOAD_DIR", str(Path.home() / ".sepas" / "uploads")))
        / role
    )


def person(db, role, uid, user):
    if role not in models:
        raise HTTPException(404)
    if (
        user
        and user["role"] != "admin"
        and (user["role"] != role or user.get(role + "_id") != uid)
    ):
        raise HTTPException(403, "دسترسی ندارید.")
    obj = db.get(models[role], uid)
    if not obj or (role == "admin" and obj.role != "admin"):
        raise HTTPException(404)
    return obj


def read(obj, role):
    path = directory(role) / obj.avatar if obj.avatar else None
    if not path or not path.is_file():
        return Response(status_code=204)
    return Response(
        path.read_bytes(),
        media_type="image/webp",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/teachers")
def directory_list(db=Depends(get_db)):
    return [
        dict(id=t.id, name=f"{t.first_name} {t.last_name}")
        for t in db.query(Teacher).order_by(Teacher.last_name)
    ]


@router.get("/teacher/{uid}")
def public_teacher(uid: int, db=Depends(get_db)):
    return read(person(db, "teacher", uid, None), "teacher")


@router.get("/{role}/{uid}")
def private(
    role: str, uid: int, db=Depends(get_db), user=Depends(get_current_user_payload)
):
    return read(person(db, role, uid, user), role)


def replace(db, role, uid, user, image=None):
    db.execute(text("UPDATE users SET id=id WHERE 0"))
    obj = person(db, role, uid, user)
    folder = directory(role)
    old = obj.avatar
    name = None
    try:
        if image:
            folder.mkdir(parents=True, exist_ok=True)
            name = uuid4().hex + ".webp"
            image.save(folder / name, "WEBP", quality=86)
        obj.avatar = name
        db.commit()
    except Exception:
        db.rollback()
        if name:
            (folder / name).unlink(missing_ok=True)
        raise
    if old:
        (folder / old).unlink(missing_ok=True)
    return {"updated": True}


@router.put("/{role}/{uid}")
def upload(
    role: str,
    uid: int,
    file: UploadFile = File(...),
    db=Depends(get_db),
    user=Depends(get_current_user_payload),
):
    raw = file.file.read(limit + 1)
    if len(raw) > limit:
        raise HTTPException(413, "حداکثر حجم عکس ۵ مگابایت است.")
    try:
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as img:
            if img.width * img.height > 25000000:
                raise ValueError()
            image = ImageOps.exif_transpose(img).convert("RGB")
            side = min(512, *image.size)
            image = ImageOps.fit(image, (side, side), Image.Resampling.LANCZOS)
            image.info.clear()
    except (ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, "تصویر معتبر JPG، PNG یا WebP انتخاب کنید.")
    return replace(db, role, uid, user, image)


@router.delete("/{role}/{uid}")
def delete(
    role: str, uid: int, db=Depends(get_db), user=Depends(get_current_user_payload)
):
    return replace(db, role, uid, user)
