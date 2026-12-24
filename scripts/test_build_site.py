"""Tests for the website export. Run: python -m pytest scripts"""
import shutil

import pytest

from build_site import APP_DIR, NOT_PUBLISHED, build_data, is_published, parse_notes, parse_steps, stamp_version
from validate import parse_recipe

RECIPE = """---
title: Test Bread
category: bread
servings: 1
source: own
status: {status}
gluten_check: {gluten_check}
created: 2026-12-24
updated: 2026-12-24
---

# Test Bread

## Ingredients

### Dough
- 500 g [[flour-blend|Flour blend]], gluten-free
- Salt, to taste

## Instructions

1. **Mix** – Mix everything.
2. **Bake** – Bake it.

## Notes

- Keeps for 2 days.
"""


def load(tmp_path, status="tested", gluten_check="passed"):
    path = tmp_path / "test-bread.md"
    path.write_text(RECIPE.format(status=status, gluten_check=gluten_check), encoding="utf-8")
    return parse_recipe(path)


@pytest.mark.parametrize(
    "status, gluten_check, published",
    [
        ("tested", "passed", True),
        ("favorite", "passed", True),
        ("untested", "passed", False),
        ("tested", "pending", False),
        ("favorite", "pending", False),
    ],
)
def test_only_safe_recipes_are_published(tmp_path, status, gluten_check, published):
    recipe = load(tmp_path, status, gluten_check)
    assert is_published(recipe["meta"]) is published
    assert len(build_data([recipe])["recipes"]) == int(published)


def test_missing_fields_are_not_published():
    assert not is_published({})


def test_export(tmp_path):
    recipe = build_data([load(tmp_path)])["recipes"][0]
    assert recipe["slug"] == "test-bread"
    assert recipe["ingredients"] == [
        {
            "amount": "500", "unit": "g", "name": "Flour blend", "note": "gluten-free",
            "group": "Dough", "links": ["flour-blend"],
        },
        {"name": "Salt", "note": "to taste", "group": "Dough"},
    ]
    assert recipe["steps"] == [
        {"title": "Mix", "text": "Mix everything."},
        {"title": "Bake", "text": "Bake it."},
    ]
    assert recipe["notes"] == ["Keeps for 2 days."]


def test_wrapped_lines_are_kept():
    assert parse_steps(["1. **Mix** – One", "   two."]) == [{"title": "Mix", "text": "One two."}]
    assert parse_notes(["- One", "  two", "", "A paragraph."]) == ["One two", "A paragraph."]


def test_version_only_changes_with_the_app_files(tmp_path):
    versions = []
    for name, extra in [("a", ""), ("b", ""), ("c", "/* changed */")]:
        dist = tmp_path / name
        shutil.copytree(APP_DIR, dist, ignore=NOT_PUBLISHED)
        with open(dist / "style.css", "a", encoding="utf-8") as style:
            style.write(extra)
        versions.append(stamp_version(dist))
        assert f'APP_VERSION = "{versions[-1]}"' in (dist / "app.js").read_text(encoding="utf-8")
    assert versions[0] == versions[1] != versions[2]
