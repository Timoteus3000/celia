"""Tests for the reference parser and the gluten check. Run: python -m pytest scripts"""
import pytest

from validate import check_ingredient_format, gluten_findings, parse_ingredient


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
