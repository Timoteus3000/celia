"""Tests for the reference parser and the gluten check. Run: python -m pytest scripts"""
import pytest

from validate import (
    check_ingredient, check_ingredient_format, check_marks, gluten_findings, parse_ingredient, unmarked_amounts, validate,
)


@pytest.mark.parametrize(
    "text, amount, unit, name, note",
    [
        ("240 ml warm milk, approx. 37 °C", "240", "ml", "warm milk", "approx. 37 °C"),
        ("1.5 tbsp cinnamon", "1.5", "tbsp", "cinnamon", None),
        ("½ tsp salt", "½", "tsp", "salt", None),
        ("1/2 tsp salt", "1/2", "tsp", "salt", None),
        ("3-4 eggs, size M", "3-4", None, "eggs", "size M"),
        ("Salt, to taste", None, None, "Salt", "to taste"),
        ("500 g [[bread-flour-blend|Bread flour blend]]", "500", "g", "Bread flour blend", None),
    ],
)
def test_parse_ingredient(text, amount, unit, name, note):
    ing = parse_ingredient(text)
    assert (ing.amount, ing.unit, ing.name, ing.note) == (amount, unit, name, note)


def test_wikilink_target():
    assert parse_ingredient("500 g [[bread-flour-blend|Bread flour blend]]").links == ["bread-flour-blend"]


@pytest.mark.parametrize(
    "text, message",
    [
        ("1,5 tbsp sugar", "decimal point"),
        ("2–3 eggs", "hyphen"),
        ("1 ½ tsp salt", "mixed numbers"),
        ("4 slices bread", "singular unit"),
        ("2 Tbsp sugar", "wrong spelling"),
    ],
)
def test_format_errors(text, message):
    errors = check_ingredient_format(parse_ingredient(text))
    assert any(message in e for e in errors), errors


@pytest.mark.parametrize("text", ["1.5 tbsp sugar", "8 cloves garlic", "2 eggs", "1 can chickpeas"])
def test_format_ok(text):
    assert check_ingredient_format(parse_ingredient(text)) == []


def findings(text):
    return gluten_findings(parse_ingredient(text))


@pytest.mark.parametrize(
    "text",
    [
        "200 g wheat flour",
        "200 g wheat flour, not gluten-free",
        "1 bottle beer",
        "100 g couscous",
        "2 tbsp barley malt syrup",
    ],
)
def test_hard_gluten_is_error(text):
    errors, _ = findings(text)
    assert errors


@pytest.mark.parametrize(
    "text",
    [
        "100 g gluten-free flour blend or regular flour",
        "4 slices bread",
        "2 tortillas",
        "1 tbsp taco seasoning",
        "1 tbsp rice flour",
    ],
)
def test_unlabeled_is_warning(text):
    errors, warnings = findings(text)
    assert not errors and warnings


def test_labeled_hard_word_needs_confirmation():
    errors, warnings = findings("50 g breadcrumbs, gluten-free")
    assert not errors and any("confirm" in w for w in warnings)


@pytest.mark.parametrize(
    "text",
    [
        "360 g gluten-free flour blend for bread/yeast dough",
        "60 g oats, certified gluten-free (crossed-grain symbol)",
        "2 tbsp soy sauce, gluten-free (e.g. tamari)",
        "100 g buckwheat flour, gluten-free",
        "50 g Gruyere, grated",
        "1 tsp oil, for the airfryer basket",
        "300 ml water or unsweetened almond milk",
    ],
)
def test_safe_lines(text):
    assert findings(text) == ([], [])


VERSION = """- Diet: egg-free
- Status: untested
- Gluten check: pending
- Replace: 60 g butter → 60 g Brand Margarine, soft
"""


def version_messages(tmp_path, text):
    path = tmp_path / "cake.md"
    path.write_text(f"""---
title: Cake
category: dessert
servings: 1
source: own
status: untested
gluten_check: pending
created: 2026-12-25
updated: 2026-12-25
---

# Cake

## Ingredients

### Dough
- 60 g butter
- 2 eggs

### Filling
- 60 g butter
- 20 g butter, melted

## Instructions

1. **Mix** – Mix it.

## Variants

{text}
""", encoding="utf-8")
    return validate(path)


def test_valid_version(tmp_path):
    assert version_messages(tmp_path, "### Egg-free\n" + VERSION) == ([], [])


@pytest.mark.parametrize(
    "text, message",
    [
        (VERSION, "needs a name"),
        ("", "is empty"),
        ("### A\n" + VERSION + "### a\n" + VERSION, "same name"),
        ("### A\n" + VERSION.replace("egg-free", "eggfree"), "unknown diet"),
        ("### A\n" + VERSION.replace("- Status: untested\n", ""), "Status"),
        ("### A\n" + VERSION.replace("pending", "ok"), "Gluten check"),
        ("### A\n" + VERSION.replace("60 g butter →", "butter →"), "different amounts"),
        ("### A\n" + VERSION.replace("60 g butter →", "milk →"), "no ingredient called"),
        ("### A\n" + VERSION.replace("→", "->"), "cannot read line"),
        ("### A\n" + VERSION + "- Replace: 60 g butter → 1 g salt", "replaced twice"),
        ("### A\n" + VERSION + "- Replace: eggs → 50 g seitan", "GLUTEN"),
        ("### A\n" + VERSION + "- Status: tested", "given twice"),
        ("### A\n" + VERSION + "- Step 2: **Bake** – Bake it.", "no step 2"),
        ("### A\n" + VERSION + "- Step 1: Mix it.", "Short title"),
        ("### A\n" + VERSION + "Some text", "cannot read line"),
    ],
)
def test_broken_versions(tmp_path, text, message):
    errors, _ = version_messages(tmp_path, text)
    assert any(message in e for e in errors), errors


def test_unlabeled_replacement_is_warning(tmp_path):
    _, warnings = version_messages(tmp_path, "### A\n" + VERSION + "- Replace: eggs → 50 g flour")
    assert any("labeled gluten-free" in w for w in warnings)


@pytest.mark.parametrize("text", ["Add {500} ml.", "{½} tsp", "{1/3} tsp", "{3-4} batches", "10 minutes"])
def test_marked_amounts_ok(text):
    assert check_marks(text) == []


@pytest.mark.parametrize("text", ["{500 ml}", "{3–4} batches", "{} g", "{500 ml", "500} ml", "{1,5} g"])
def test_broken_marks_are_errors(text):
    assert check_marks(text)


def test_marks_in_the_name_are_errors():
    assert check_ingredient(parse_ingredient("5 g about {2} salt"))[0]
    assert not check_ingredient(parse_ingredient("5 g salt, about {1} tsp"))[0]


def test_unmarked_amounts_are_found():
    ingredients = [parse_ingredient(text) for text in ("65 g butter", "2-3 tbsp oil", "3 eggs", "1.5 g salt")]
    assert len(unmarked_amounts(["Add 65 g butter and 2-3 tbsp oil"], ingredients)) == 2
    assert unmarked_amounts(["Add {65} g, 165 g, 65 glasses, 3 eggs, 11.5 g"], ingredients) == []
