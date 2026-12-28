"""Tests for the website export. Run: python -m pytest scripts"""
import shutil

import pytest
from PIL import Image

import build_site
from build_site import APP_DIR, NOT_PUBLISHED, build_data, is_published, missing_checks, parse_notes, parse_steps, stamp_version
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
def test_only_safe_recipes_are_published_without_a_warning(tmp_path, status, gluten_check, published):
    recipe = load(tmp_path, status, gluten_check)
    data = build_data([recipe])
    assert is_published(recipe["meta"]) is published
    assert len(data["recipes"]) == int(published)
    assert [(r["untested"], r["gluten_pending"]) for r in data["unchecked"]] == (
        [] if published else [(status == "untested", gluten_check == "pending")])


def test_missing_fields_are_not_published():
    assert not is_published({})
    assert missing_checks({}) == {"untested": True, "gluten_pending": True}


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


def test_photos_get_a_preview(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "IMAGES_DIR", tmp_path)
    Image.new("RGB", (900, 1200), "green").save(tmp_path / "bread.jpg")
    build_site.copy_images(["bread.jpg"], tmp_path / "dist" / "images")
    assert (tmp_path / "dist/images/bread.jpg").read_bytes() == (tmp_path / "bread.jpg").read_bytes()
    assert Image.open(tmp_path / "dist/images/small/bread.jpg").size == build_site.PREVIEW_SIZE


VERSIONS = """## Variants

### Salt-free
- Diet: vegan
- Status: tested
- Gluten check: passed
- Description: Without salt.
- Replace: salt → 5 g Brand Herbs, dried
- Step 2: **Bake longer** – Bake it well.
- Note: Tastes mild.

### Not cooked yet
- Diet: vegan
- Status: untested
- Gluten check: passed
- Replace: salt → 5 g herbs

### Not checked yet
- Diet: vegan
- Status: favorite
- Gluten check: pending
- Replace: salt → 5 g herbs

## Notes"""


def load_versions(tmp_path, **fields):
    load(tmp_path, **fields)
    path = tmp_path / "test-bread.md"
    path.write_text(path.read_text(encoding="utf-8").replace("## Notes", VERSIONS), encoding="utf-8")
    return build_data([parse_recipe(path)])["recipes"]


def test_only_safe_versions_are_published(tmp_path):
    recipe = load_versions(tmp_path)[0]
    assert recipe["variants"] == [{
        "id": "salt-free", "name": "Salt-free", "diet": ["vegan"], "description": "Without salt.",
        "ingredients": [
            recipe["ingredients"][0],
            {"amount": "5", "unit": "g", "name": "Brand Herbs", "note": "dried", "group": "Dough", "replaces": "Salt"},
        ],
        "steps": [recipe["steps"][0], {"title": "Bake longer", "text": "Bake it well."}],
        "notes": ["Tastes mild."],
    }]
    assert recipe["steps"][1]["title"] == "Bake"  # the original stays as it is
    assert [(v["id"], v["untested"], v["gluten_pending"]) for v in recipe["unchecked_variants"]] == [
        ("not-cooked-yet", True, False), ("not-checked-yet", False, True)]


def test_safe_version_of_an_unchecked_recipe_is_not_published(tmp_path):
    assert load_versions(tmp_path, gluten_check="pending") == []
