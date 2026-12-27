#!/usr/bin/env python3
"""Add photos to a recipe: python scripts/add_photo.py <recipe> <photo> [<photo> ...]

Saves a small copy of each photo in cookbook/images/, without location or camera
data, and adds it to the recipe's `images`. The first photo is the cover. The
original photos are not changed.
"""
from __future__ import annotations

import re
import sys
from datetime import date
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from validate import IMAGES_DIR, RECIPES_DIR, SCHEMA, parse_recipe

MAX_PHOTOS = SCHEMA["properties"]["images"]["maxItems"]
MAX_SIDE = 1200  # pixels
TARGET_BYTES = 150 * 1024
IMAGES_RE = re.compile(r"^images:[^\r\n]*(?:\r?\n[ \t]*- [^\r\n]*)*", re.MULTILINE)  # [a, b] or one per line
UPDATED_RE = re.compile(r"^updated:[^\r\n]*", re.MULTILINE)


def open_photo(path: Path) -> Image.Image:
    """The photo, turned the right way up."""
    with Image.open(path) as photo:
        return ImageOps.exif_transpose(photo).convert("RGB")


def to_jpeg(photo: Image.Image, quality: int) -> bytes:
    """Keeps the color profile, but no other metadata."""
    clean = Image.new("RGB", photo.size)
    clean.paste(photo)
    buffer = BytesIO()
    clean.save(
        buffer, "JPEG", quality=quality, optimize=True, progressive=True,
        icc_profile=photo.info.get("icc_profile"),
    )
    return buffer.getvalue()


def shrink(photo: Image.Image) -> bytes:
    photo = photo.copy()
    photo.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    for quality in range(85, 45, -5):
        data = to_jpeg(photo, quality)
        if len(data) <= TARGET_BYTES:
            break
    return data


def free_name(slug: str, taken: set[str]) -> str:
    """crepes.jpg, crepes-2.jpg, crepes-3.jpg ..."""
    number = 1
    while True:
        name = f"{slug}.jpg" if number == 1 else f"{slug}-{number}.jpg"
        if name not in taken:
            return name
        number += 1


def add_photos(
    slug: str, photos: list[Path], recipes_dir: Path = RECIPES_DIR, images_dir: Path = IMAGES_DIR
) -> list[str]:
    """Nothing is written unless every photo can be read. Returns the new file names."""
    path = recipes_dir / f"{slug}.md"
    if not path.exists():
        raise ValueError(f"no recipe called '{slug}' in {recipes_dir}")
    images = list(parse_recipe(path)["meta"].get("images") or [])
    if len(images) + len(photos) > MAX_PHOTOS:
        raise ValueError(f"a recipe can have {MAX_PHOTOS} photos, '{slug}' already has {len(images)}")

    taken = {file.name.lower() for file in images_dir.iterdir()} | set(images)
    new: dict[str, bytes] = {}
    for photo in photos:
        try:
            data = shrink(open_photo(photo))
        except OSError as exc:
            raise ValueError(f"cannot read the photo {photo}: {exc}") from exc
        new[free_name(slug, taken | set(new))] = data

    with open(path, encoding="utf-8", newline="") as file:  # keep the line endings
        text = file.read()
    text, found = IMAGES_RE.subn(f"images: [{', '.join([*images, *new])}]", text, count=1)
    if not found:
        raise ValueError(f"{path.name} has no 'images:' line, add 'images: []' to the frontmatter")
    text = UPDATED_RE.sub(f"updated: {date.today().isoformat()}", text, count=1)

    for name, data in new.items():
        (images_dir / name).write_bytes(data)
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.write(text)
    return list(new)


def main(args: list[str]) -> int:
    if len(args) < 2:
        print(__doc__)
        return 1
    slug, photos = Path(args[0]).stem, [Path(arg) for arg in args[1:]]
    try:
        names = add_photos(slug, photos)
    except ValueError as exc:
        print(f"Nothing added: {exc}")
        return 1
    for name in names:
        print(f"Added cookbook/images/{name} ({(IMAGES_DIR / name).stat().st_size // 1024} KB)")
    for photo in photos:
        if photo.resolve().parent == IMAGES_DIR.resolve():
            print(f"Move or delete the original before you commit: {photo.name}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
