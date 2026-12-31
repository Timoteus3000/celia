"""Tests for the translations. Run: python -m pytest scripts"""
import io
import json

import pytest

import confirm_translation
import translations
from translations import check_pair, check_translation, export_translation, pair_ids, parse_translation, recipe_texts
from validate import RECIPES_DIR, parse_recipe

RECIPE = """---
title: Cake
category: baking
servings: 1
servings_unit: pieces
source: own
status: untested
gluten_check: pending
diet: [vegetarian]
created: 2026-12-31
updated: 2026-12-31
---

# Cake

## Ingredients

### Dough
- 200 g flour blend, gluten-free, about {1.5} cups
- 50 g butter

## Instructions

1. **Mix** – Mix {200} g flour blend and butter.
2. **Bake** – Bake for 1.5 hours.

## Variants

### Vegan
- Diet: vegan
- Status: untested
- Gluten check: pending
- Replace: butter → 40 g margarine, vegan
- Step 1: **Stir** – Stir it.
- Note: Tastes good.

## Notes

- May contain traces of gluten if you use other flour.
"""

GERMAN = {
    "Cake": "Kuchen", "pieces": "Stück", "Dough": "Teig",
    "flour blend, gluten-free, about {1.5} cups": "Mehlmischung, glutenfrei, etwa {1.5} Tassen",
    "butter": "Butter",
    "**Mix** – Mix {200} g flour blend and butter.": "**Mischen** – {200} g Mehlmischung und Butter mischen.",
    "**Bake** – Bake for 1.5 hours.": "**Backen** – 1,5 Stunden backen.",
    "Vegan": "Vegan", "margarine, vegan": "Margarine, vegan", "**Stir** – Stir it.": "**Rühren** – Rühren.",
    "Tastes good.": "Schmeckt gut.",
    "May contain traces of gluten if you use other flour.": "Kann mit anderem Mehl Spuren von Gluten enthalten.",
}


@pytest.fixture
def cake(tmp_path, monkeypatch):
    """A recipe and a function that writes its German file."""
    monkeypatch.setattr(translations, "TRANSLATIONS_DIR", tmp_path)
    path = tmp_path / "cake.md"
    path.write_text(RECIPE, encoding="utf-8")

    def write(changes=None):
        pairs = {**GERMAN, **(changes or {})}
        (tmp_path / "de").mkdir(exist_ok=True)
        text = "\n".join(f"> {english}\n\n{german}\n" for english, german in pairs.items() if german)
        (tmp_path / "de" / "cake.md").write_text(text, encoding="utf-8")

    write()
    return parse_recipe(path), write


def test_complete_translation(cake):
    recipe, _ = cake
    assert set(recipe_texts(recipe)) == set(GERMAN)
    assert check_translation(recipe, "de") == ([], [])
    result = export_translation(recipe, "de", {})
    assert result["title"] == "Kuchen"
    assert result["ingredients"][0] == {"name": "Mehlmischung", "note": "glutenfrei, etwa {1.5} Tassen", "group": "Teig"}
    assert result["steps"][1] == {"title": "Backen", "text": "1,5 Stunden backen."}
    vegan = result["versions"]["vegan"]
    assert vegan["ingredients"][1] == {"name": "Margarine", "note": "vegan", "group": "Teig", "replaces": "Butter"}
    assert [step["title"] for step in vegan["steps"]] == ["Rühren", "Backen"]
    assert (result["missing"], result["checked"]) == (0, False)


def test_changed_english_text_is_shown_in_english(cake):
    recipe, write = cake
    write({"butter": None, "old butter": "alte Butter"})
    errors, warnings = check_translation(recipe, "de")
    assert not errors
    assert "not translated" in warnings[0] and "anymore" in warnings[1]
    result = export_translation(recipe, "de", {})
    assert result["ingredients"][1]["name"] == "butter" and result["missing"] == 1


@pytest.mark.parametrize("kind, english, german, message", [
    ("step", "**Bake** – Bake for 20 minutes.", "**Backen** – 25 Minuten backen.", "different numbers"),
    ("step", "**Mix** – Add {20} g.", "**Mischen** – 20 g zugeben.", "different {amounts}"),
    ("step", "**Mix** – Add flour.", "**Mischen** – Weizenmehl zugeben.", "GLUTEN"),
    ("step", "**Mix** – Stir.", "Rühren.", "must look like"),
    ("ingredient", "oats, gluten-free", "Haferflocken", "'gluten-free' is missing"),
    ("ingredient", "oats, gluten-free", "Haferflocken, nicht glutenfrei", "must be labeled"),
    ("ingredient", "broth, gluten-free", "Brühe, glutenfrei, kann Spuren von Gluten enthalten", "traces"),
    ("note", "May contain traces of gluten.", "Enthält kein Gluten.", "traces"),
    ("note", "Use {2} eggs.", "Nimm {2} Eier.", "{} only works"),
])
def test_wrong_translations_are_errors(kind, english, german, message):
    assert any(message in error for error in check_pair(kind, english, german))


def test_diet_is_checked_in_german(cake):
    recipe, write = cake
    write({"margarine, vegan": "Butter"})
    assert any("Butter" in error or "butter" in error for error in check_translation(recipe, "de")[0])


@pytest.mark.parametrize("text", ["> a\n\n> b\n\nB", "A", "> a\n\nA\n\nB", "> a", "> a\n\nA\n\n> a\n\nB"])
def test_unreadable_files(text):
    with pytest.raises(ValueError):
        parse_translation(text)


def test_confirm(cake, tmp_path, monkeypatch, capsys):
    recipe, write = cake
    folder = tmp_path / "recipes"
    folder.mkdir()
    (folder / "cake.md").write_text(RECIPE, encoding="utf-8")
    checks = tmp_path / "checks.json"
    monkeypatch.setattr(translations, "CHECKS_FILE", checks)
    monkeypatch.setattr(confirm_translation, "RECIPES_DIR", folder)

    def run(answer):
        monkeypatch.setattr("sys.stdin", io.StringIO(answer))
        code = confirm_translation.main(["de"])
        return code, capsys.readouterr().out

    assert run("no\n")[0] == 1 and not checks.exists()
    code, out = run("yes\n")
    assert code == 0 and "→ Kuchen" in out
    saved = json.loads(checks.read_text(encoding="utf-8"))
    assert export_translation(recipe, "de", saved)["checked"]
    write({"butter": "weiche Butter"})
    assert not export_translation(recipe, "de", saved)["checked"]
    code, out = run("yes\n")
    assert code == 0 and "weiche Butter" in out and "Kuchen" not in out


def test_unknown_language_or_recipe():
    assert confirm_translation.main([]) == 1
    assert confirm_translation.main(["xx"]) == 1
    assert confirm_translation.main(["de", "no-such-recipe"]) == 1


def test_ids_are_unique():
    for path in RECIPES_DIR.glob("*.md"):
        recipe = parse_recipe(path)
        pairs = translations.load_translation("de", path.stem)
        assert len(pair_ids(recipe, pairs)) == len(pairs)
