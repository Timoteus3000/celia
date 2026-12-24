#!/usr/bin/env python3
"""Build the website: copy app/ to app/dist/ and write recipes.json next to it.

Only recipes that are tested (or favorite) AND gluten_check: passed are
published. The build stops if any recipe has validation errors.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

from validate import CATEGORIES, IMAGES_DIR, RECIPES_DIR, ROOT, WIKILINK_RE, parse_recipe, validate

APP_DIR = ROOT / "app"
DIST_DIR = APP_DIR / "dist"
NOT_PUBLISHED = shutil.ignore_patterns("dist", "README.md", "recipes.json")

STEP_RE = re.compile(r"^\d+\. \*\*([^*]+)\*\* – (.*)$")
META_FIELDS = [
    "title", "description", "category", "tags", "servings", "servings_unit",
    "prep_time", "cook_time", "rest_time", "difficulty", "diet", "source",
    "source_detail", "image", "updated",
]


def is_published(meta: dict) -> bool:
    return meta.get("status") in ("tested", "favorite") and meta.get("gluten_check") == "passed"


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


def export_recipe(recipe: dict) -> dict:
    meta = recipe["meta"]
    return {
        "slug": recipe["slug"],
        **{key: meta[key] for key in META_FIELDS if meta.get(key) not in (None, "", [])},
        "ingredients": [
            {
                key: value
                for key in ("amount", "unit", "name", "note", "group", "links")
                if (value := getattr(ing, key))
            }
            for ing in recipe["ingredients"]
        ],
        "steps": parse_steps(recipe["sections"]["Instructions"]),
        "notes": parse_notes(recipe["sections"].get("Notes", [])),
    }


def build_data(recipes: list[dict]) -> dict:
    published = [export_recipe(r) for r in recipes if is_published(r["meta"])]
    published.sort(key=lambda r: r["title"].lower())
    return {"categories": CATEGORIES, "recipes": published}


def main() -> int:
    paths = sorted(RECIPES_DIR.glob("*.md"))
    broken = [path.name for path in paths if validate(path)[0]]
    if broken:
        print(f"Not built, these recipes have errors: {', '.join(broken)}")
        print("Run: python scripts/validate.py")
        return 1

    recipes = [parse_recipe(path) for path in paths]
    data = build_data(recipes)

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    shutil.copytree(APP_DIR, DIST_DIR, ignore=NOT_PUBLISHED)
    (DIST_DIR / "recipes.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    images = [r["image"] for r in data["recipes"] if "image" in r]
    if images:
        (DIST_DIR / "images").mkdir()
        for image in images:
            shutil.copy2(IMAGES_DIR / image, DIST_DIR / "images" / image)

    slugs = {r["slug"] for r in data["recipes"]}
    hidden = [r["slug"] for r in recipes if r["slug"] not in slugs]
    print(f"{len(slugs)} recipes published to {DIST_DIR.relative_to(ROOT)}")
    if hidden:
        print(f"Hidden (not tested or gluten check pending): {', '.join(hidden)}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
