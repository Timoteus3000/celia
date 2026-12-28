"""Tests for the reference parser and the gluten check. Run: python -m pytest scripts"""
import pytest
from PIL import Image

from validate import (
    check_diet, check_ingredient, check_ingredient_format, check_marks, check_photos, check_step_gluten,
    gluten_findings, parse_ingredient, passed_checks, parse_recipe, stray_media, unmarked_amounts, validate,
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
def test_unlabeled_is_error(text):
    errors, _ = findings(text)
    assert any("must be labeled" in error for error in errors)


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


VERSION = """- Diet: nut-free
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
        ("### A\n" + VERSION.replace("nut-free", "nutfree"), "unknown diet"),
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


def test_unlabeled_replacement_is_error(tmp_path):
    errors, _ = version_messages(tmp_path, "### A\n" + VERSION + "- Replace: eggs → 50 g flour")
    assert any("labeled gluten-free" in e for e in errors)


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


@pytest.mark.parametrize("name", [
    "filo pastry", "puff pastry", "udon", "ramen", "pretzels", "croutons", "breaded chicken", "vital gluten",
    "baguette", "croissant", "naan", "Weizenmehl", "Dinkelmehl", "Grieß", "Gerstenmalz", "Paniermehl",
])
def test_more_gluten_words_are_errors(name):
    assert findings(f"200 g {name}")[0]


@pytest.mark.parametrize("name", [
    "pizza dough", "penne", "macaroni", "pita", "hoisin sauce", "miso paste", "instant pudding", "fish fingers",
    "plant-based mince", "tamari", "Gemüsebrühe", "Eiernudeln", "Toastbrot", "stuffing", "lager", "milk chocolate", "white couverture", "Haferflocken", "Sojasoße", "Nudeln",
])
def test_more_gluten_words_need_a_label(name):
    assert findings(f"200 g {name}")[0]
    assert findings(f"200 g {name}, gluten-free") == ([], [])
    assert findings(f"200 g {name}, glutenfrei") == ([], [])
    assert findings(f"200 g {name}, nicht glutenfrei")[0]


@pytest.mark.parametrize("text", ["200 g Buchweizen", "100 g Maisgrieß", "20 g Schmalz", "2 eggs", "100 g Reis"])
def test_safe_german_words(text):
    assert findings(text) == ([], [])


@pytest.mark.parametrize("text, diets", [
    ("3 eggs", {"egg-free", "vegan"}),
    ("450 ml milk, 1.5% fat", {"lactose-free", "vegan"}),
    ("450 ml MinusL H-Milch laktosefrei", {"vegan"}),
    ("250 g quark, lactose-free", {"vegan"}),
    ("600 g lean turkey mince", {"vegetarian", "vegan"}),
    ("500 g Hackfleisch", {"vegetarian", "vegan"}),
    ("50 g cashews, optional", {"nut-free"}),
    ("300 ml water or almond milk", {"nut-free"}),
    ("30 g butter or vegan margarine", {"lactose-free", "vegan"}),
    ("1 tbsp honey", {"vegan"}),
    ("400 g chicken, with vegan sauce", {"vegetarian", "vegan"}),
    ("400 g chicken in vegan sauce", {"vegetarian", "vegan"}),
    ("500 g mince, vegan", set()),
    ("500 g Hähnchenbrust", {"vegetarian", "vegan"}),
    ("200 ml Schlagsahne", {"lactose-free", "vegan"}),
    ("50 g Cashewkerne", {"nut-free"}),
    ("30 g Sonnenblumenkerne", set()),
    ("625 g Beyond Meat veganes Hack, gluten-free", set()),
    ("250 g Alpro Skyr Style Natur", set()),
    ("200 ml coconut milk", set()),
    ("1 eggplant", set()),
    ("1 pinch nutmeg", set()),
    ("30 g 3PAULY Ei-Ersatz", set()),
    ("50 g margarine, dairy-free, egg-free, nut-free", set()),
])
def test_diet(text, diets):
    ingredient = parse_ingredient(text)
    every = ["vegetarian", "vegan", "lactose-free", "egg-free", "nut-free"]
    assert {diet for diet in every if check_diet([diet], [ingredient])} == diets


PASSED = """---
title: Cake
category: dessert
servings: 1
source: own
status: tested
gluten_check: passed
created: 2026-12-25
updated: 2026-12-25
---

# Cake

## Ingredients

- 60 g butter, about {4} tbsp
- 2 eggs

## Instructions

1. **Mix** – Mix it.

## Variants

### Other
- Diet: vegetarian
- Status: tested
- Gluten check: passed
- Replace: eggs → 3 bananas
"""


def test_passed_only_counts_for_confirmed_ingredients(tmp_path):
    path = tmp_path / "cake.md"

    def errors(text, checks):
        path.write_text(text, encoding="utf-8")
        return validate(path, checks)[0]

    assert ["not confirmed" in e for e in errors(PASSED, {})] == [True, True]
    checks = passed_checks(parse_recipe(path))
    assert set(checks) == {"cake", "cake/other"}
    assert errors(PASSED, checks) == []
    assert errors(PASSED.replace("60 g", "90 g").replace("{4}", "{6}"), checks) == []  # only the amount
    changed = errors(PASSED.replace("- 2 eggs", "- 2 eggs\n- 5 g new powder"), checks)
    assert len(changed) == 2 and all("new: new powder" in e for e in changed)  # also in the version
    only_version = errors(PASSED.replace("3 bananas", "3 plums"), checks)
    assert len(only_version) == 1 and "gone: bananas" in only_version[0]
    assert errors(PASSED.replace("passed", "pending").replace("2 eggs", "2 large eggs").replace("eggs →", "large eggs →"), checks) == []


def test_photos(tmp_path):
    def save(name, size=(300, 300), **options):
        Image.effect_noise(size, 80).convert("RGB").save(tmp_path / name, **options)

    location = Image.Exif()
    location.get_ifd(0x8825)[1] = "N"
    (tmp_path / ".gitkeep").touch()
    save("cake.jpg")
    assert check_photos(tmp_path, {"cake.jpg"}) == ([], [])
    assert check_photos(tmp_path, set())[1] == ["cake.jpg is not used by any recipe"]
    for name, options, message in [
        ("IMG_1.jpg", {}, "add photos with"),
        ("a.png", {}, "add photos with"),
        ("where.jpg", {"exif": location}, "maybe your location"),
        ("xmp.jpg", {"xmp": b"<x/>"}, "maybe your location"),
        ("big.jpg", {"size": (2000, 2000)}, "KB"),
    ]:
        save(name, **options)
        errors, _ = check_photos(tmp_path, {"cake.jpg", name})
        assert len(errors) == 1 and message in errors[0], errors
        (tmp_path / name).unlink()
    (tmp_path / "text.jpg").write_text("no photo")
    assert "cannot be read" in check_photos(tmp_path, {"cake.jpg", "text.jpg"})[0][0]


@pytest.mark.parametrize("note", [
    "not certified gluten-free", "without gluten-free label", "isn't gluten-free", "isn’t gluten-free",
    "never gluten-free", "no gluten-free claim", "use gluten-free if you need to", "preferably gluten-free",
    "gluten-free, may contain traces of gluten", "gluten-free (may contain gluten)", "glutenfrei, kann Spuren von Gluten enthalten",
])
def test_false_labels_are_errors(note):
    assert findings(f"100 g oats, {note}")[0]


@pytest.mark.parametrize("text", [
    "200 g white couverture, gluten-free and without a gluten trace warning",
    "100 g oats, gluten\u2011free",  # non-breaking hyphen
    "250 g yogurt, ohne Zucker, gluten-free",
    "50 ml water, to thin it",
])
def test_real_labels_are_fine(text):
    assert findings(text) == ([], [])


def test_label_only_counts_for_its_own_part():
    assert findings("100 g gluten-free pasta and wheat flour")[0]
    assert findings("200 g Bla\u0308tterteig")[0]  # ä typed as two characters


def test_gluten_in_steps():
    assert check_step_gluten(["1. **Coat** – Use gluten-free breadcrumbs."]) == []
    assert check_step_gluten(["1. **Coat** – Use gluten-free flour, then wheat flour."])
    assert check_step_gluten(["1. **Coat** – Use not gluten-free breadcrumbs."])


@pytest.mark.parametrize("old, new, message", [
    ("- 2 eggs", "- 2 eggs\n* 100 g wheat flour", "cannot be read"),
    ("- 2 eggs", "- 2 eggs\n  - 100 g wheat flour", "cannot be read"),
    ("- 2 eggs", "- 2 eggs\n100 g wheat flour", "cannot be read"),
    ("- 2 eggs", "- 2 eggs\n### Wheat flour mix", "GLUTEN"),
    ("## Ingredients", "Use wheat flour.\n\n## Ingredients", "must be in a section"),
    ("## Variants", "## Ingredients\n\n- 5 g salt\n\n## Variants", "already exists"),
    ("status: tested", "status: untested\nstatus: tested", "given twice"),
    ("Mix it.", "Mix it. Dust with flour.", "changed after"),
    ("## Variants", "## Notes\n\n- Spelt flour works too.\n\n## Variants", "changed after"),
    ("- Replace:", "- Note: Or use bread.\n- Replace:", "changed after"),
    ("- 2 eggs", "- 2 eggs\n- 5 g [[cinnamon-rolls|mix]]", "is passed, but uses"),
])
def test_ways_around_the_check(tmp_path, old, new, message):
    path = tmp_path / "cake.md"
    path.write_text(PASSED, encoding="utf-8")
    checks = passed_checks(parse_recipe(path))
    assert PASSED.count(old) >= 1
    path.write_text(PASSED.replace(old, new, 1), encoding="utf-8")
    errors, _ = validate(path, checks)
    assert any(message in e for e in errors), errors


def test_media_outside_the_images_folder(tmp_path):
    for name in ("cookbook/images/a.jpg", "app/icons/icon.png", "app/dist/b.jpg", "cookbook/recipes/IMG_1.JPG", "c.heic", "app/icons/d.jpg"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    assert sorted(e.split(":")[0] for e in stray_media(tmp_path)) == ["./c.heic", "app/icons/d.jpg", "cookbook/recipes/IMG_1.JPG"]
