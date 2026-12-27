"""One-time, opt-in import of the former public/images/teachers directory."""

from argparse import ArgumentParser
from pathlib import Path
from PIL import Image, ImageOps

import app.database.models  # noqa: F401
import app.core.config  # noqa: F401
from app.database.session import SessionLocal
from app.features.teachers.model import Teacher
from app.photos import replace, limit


def main():
    parser = ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error("Choose the existing public/images/teachers directory")
    with SessionLocal() as db:
        for path in sorted(args.folder.glob("*.jpg")):
            if not path.stem.isdecimal():
                continue
            teacher = db.get(Teacher, int(path.stem))
            if not teacher or teacher.avatar or path.stat().st_size > limit:
                continue
            print(path.name, teacher.first_name, teacher.last_name)
            if args.apply:
                with Image.open(path) as original:
                    image = ImageOps.exif_transpose(original).convert("RGB")
                    side = min(512, *image.size)
                    image = ImageOps.fit(image, (side, side), Image.Resampling.LANCZOS)
                    image.info.clear()
                    replace(db, "teacher", teacher.id, {"role": "admin"}, image)


if __name__ == "__main__":
    main()
