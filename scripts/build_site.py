#!/usr/bin/env python3
"""Build the website: copy app/ to app/dist/ and write recipes.json next to it.

Only recipes that are tested (or favorite) AND gluten_check: passed are in
`recipes`. All others are in `unchecked`, which the app hides until the reader
asks for them, and then shows with a warning. Versions (## Variants) need both
as well, otherwise they are in `unchecked_variants`. Old copies of the app don't
know these lists, so they can never show such a recipe without the warning.
The build stops if any recipe has validation errors.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageOps

from add_photo import open_photo, to_jpeg
from validate import (
    CATEGORIES, IMAGES_DIR, RECIPES_DIR, ROOT, WIKILINK_RE, Ingredient, Variant, parse_recipe, validate,
    variant_ingredients,
)

APP_DIR = ROOT / "app"
DIST_DIR = APP_DIR / "dist"
VERSION_LINE = 'const APP_VERSION = "dev";'  # in app.js
PREVIEW_SIZE = (640, 360)  # 16:9, like the cards in style.css
NOT_PUBLISHED = shutil.ignore_patterns("dist", "README.md", "recipes.json")

STEP_RE = re.compile(r"^\d+\. \*\*([^*]+)\*\* – (.*)$")
META_FIELDS = [
    "title", "description", "category", "tags", "servings", "servings_unit",
    "prep_time", "cook_time", "rest_time", "difficulty", "diet", "source",
    "source_detail", "images", "updated",
]


def is_published(meta: dict) -> bool:
    return meta.get("status") in ("tested", "favorite") and meta.get("gluten_check") == "passed"


def missing_checks(meta: dict) -> dict:
    return {
        "untested": meta.get("status") not in ("tested", "favorite"),
        "gluten_pending": meta.get("gluten_check") != "passed",
    }


def plain_links(text: str) -> str:
    return WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), text)


def parse_steps(lines: list[str]) -> list[dict]:
    steps: list[dict] = []
    for line in lines:
        text = plain_links(line.strip())
        match = STEP_RE.match(text)
        if match:
            steps.append({"title": match.group(1), "text": match.group(2)})
        elif text and steps:
            steps[-1]["text"] += f" {text}"
    return steps


def parse_notes(lines: list[str]) -> list[str]:
    notes: list[str] = []
    new_note = True
    for line in lines:
        text = plain_links(line.strip())
        if not text:
            new_note = True
        elif text.startswith("- ") or new_note:
            notes.append(text.removeprefix("- "))
            new_note = False
        else:
            notes[-1] += f" {text}"
    return notes


def variant_meta(variant: Variant) -> dict:
    return {"status": variant.status, "gluten_check": variant.gluten_check}


def export_ingredient(ing: Ingredient, replaces: str | None = None) -> dict:
    keys = ("amount", "unit", "name", "note", "group", "links")
    result = {key: value for key in keys if (value := getattr(ing, key))}
    return {**result, "replaces": replaces} if replaces else result


def export_variant(recipe: dict, variant: Variant) -> dict:
    """The complete ingredients and steps, so the app doesn't have to merge anything."""
    steps = parse_steps(recipe["sections"]["Instructions"])
    for number, text in variant.steps.items():
        steps[number - 1] = parse_steps([f"{number}. {text}"])[0]
    result = {
        "id": variant.slug,
        "name": variant.name,
        "diet": variant.diet,
        "ingredients": [export_ingredient(*pair) for pair in variant_ingredients(recipe, variant)],
        "steps": steps,
        "notes": [plain_links(note) for note in variant.notes],
    }
    return {**result, "description": variant.description} if variant.description else result


def export_recipe(recipe: dict) -> dict:
    meta = recipe["meta"]
    variants, unchecked = [], []
    for variant in recipe["variants"]:
        checks = variant_meta(variant)
        if is_published(checks):
            variants.append(export_variant(recipe, variant))
        else:
            unchecked.append({**export_variant(recipe, variant), **missing_checks(checks)})
    return {
        "slug": recipe["slug"],
        **{key: meta[key] for key in META_FIELDS if meta.get(key) not in (None, "", [])},
        "ingredients": [export_ingredient(ing) for ing in recipe["ingredients"]],
        "steps": parse_steps(recipe["sections"]["Instructions"]),
        "notes": parse_notes(recipe["sections"].get("Notes", [])),
        **({"variants": variants} if variants else {}),
        **({"unchecked_variants": unchecked} if unchecked else {}),
    }


def build_data(recipes: list[dict]) -> dict:
    recipes = sorted(recipes, key=lambda r: r["meta"]["title"].lower())
    return {
        "categories": CATEGORIES,
        "recipes": [export_recipe(r) for r in recipes if is_published(r["meta"])],
        "unchecked": [
            {**export_recipe(r), **missing_checks(r["meta"])} for r in recipes if not is_published(r["meta"])
        ],
    }


def stamp_version(dist: Path) -> str:
    """Write an ID made from the app files into app.js. Recipes don't change it."""
    digest = hashlib.sha256()
    for path in sorted(p for p in dist.rglob("*") if p.is_file()):
        digest.update(path.relative_to(dist).as_posix().encode())
        digest.update(path.read_bytes())
    version = digest.hexdigest()[:8]
    script = dist / "app.js"
    code = script.read_text(encoding="utf-8")
    if code.count(VERSION_LINE) != 1:
        raise ValueError(f"app.js must contain this line exactly once: {VERSION_LINE}")
    script.write_text(
        code.replace(VERSION_LINE, VERSION_LINE.replace("dev", version)), encoding="utf-8"
    )
    return version


def copy_images(names: list[str], target: Path) -> None:
    """Copy the photos and make a small preview of each for the start page."""
    (target / "small").mkdir(parents=True)
    for name in names:
        shutil.copy2(IMAGES_DIR / name, target / name)
        preview = ImageOps.fit(open_photo(IMAGES_DIR / name), PREVIEW_SIZE, Image.Resampling.LANCZOS)
        (target / "small" / name).write_bytes(to_jpeg(preview, quality=75))


def build(dist: Path) -> dict:
    """Write the complete website to dist and return the published data."""
    data = build_data([parse_recipe(path) for path in sorted(RECIPES_DIR.glob("*.md"))])
    if dist.exists():
        shutil.rmtree(dist)
    shutil.copytree(APP_DIR, dist, ignore=NOT_PUBLISHED)
    data["app"] = stamp_version(dist)
    (dist / "recipes.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    recipes = data["recipes"] + data["unchecked"]
    copy_images([name for r in recipes for name in r.get("images", [])], dist / "images")
    return data


def main() -> int:
    paths = sorted(RECIPES_DIR.glob("*.md"))
    broken = [path.name for path in paths if validate(path)[0]]
    if broken:
        print(f"Not built, these recipes have errors: {', '.join(broken)}")
        print("Run: python scripts/validate.py")
        return 1

    data = build(DIST_DIR)
    print(f"{len(data['recipes'])} recipes published to {DIST_DIR.relative_to(ROOT)}")
    unchecked = [r["slug"] for r in data["unchecked"]] + [
        f"{r['slug']} ({v['name']})"
        for r in data["recipes"] + data["unchecked"] for v in r.get("unchecked_variants", [])
    ]
    if unchecked:
        print(f"Only shown with a warning (not tested or gluten check pending): {', '.join(unchecked)}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
