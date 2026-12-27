"""Tests for the photo script. Run: python -m pytest scripts"""
from datetime import date

import pytest
from PIL import Image

from add_photo import MAX_SIDE, TARGET_BYTES, add_photos
from validate import parse_recipe

RECIPE = """---
title: Test Bread
{images}
updated: 2026-01-01
---

# Test Bread

## Notes

- images: this line stays.
"""


@pytest.fixture
def add(tmp_path):
    """Returns add(images line, photos) -> (new names, recipe images)."""
    recipes, images = tmp_path / "recipes", tmp_path / "images"
    recipes.mkdir()
    images.mkdir()

    def add(line, photos):
        path = recipes / "test-bread.md"
        path.write_text(RECIPE.format(images=line), encoding="utf-8", newline="\r\n")
        names = add_photos("test-bread", photos, recipes, images)
        return names, parse_recipe(path)["meta"]["images"]

    add.recipe, add.images = recipes / "test-bread.md", images
    return add


@pytest.fixture
def photo(tmp_path):
    """A noisy phone photo: stored sideways, with a location."""
    path = tmp_path / "IMG 1.JPG"
    exif = Image.Exif()
    exif[274] = 6  # turn right
    exif[271] = "Phone"
    exif.get_ifd(0x8825)[1] = "N"
    Image.effect_noise((2000, 1500), 60).convert("RGB").save(path, exif=exif)
    assert Image.open(path).getexif().get_ifd(0x8825)
    return path


def test_photo_is_small_upright_and_has_no_location(add, photo):
    before = photo.read_bytes()
    assert add("images: []", [photo]) == (["test-bread.jpg"], ["test-bread.jpg"])
    with Image.open(add.images / "test-bread.jpg") as small:
        assert small.size == (MAX_SIDE * 3 // 4, MAX_SIDE)
        assert not small.getexif() and "exif" not in small.info
    assert photo.read_bytes() == before


def test_normal_photo_reaches_the_target_size(add, tmp_path):
    Image.linear_gradient("L").resize((4000, 3000)).convert("RGB").save(tmp_path / "a.png")
    add("images: []", [tmp_path / "a.png"])
    assert (add.images / "test-bread.jpg").stat().st_size <= TARGET_BYTES


def test_recipe_keeps_everything_else(add, photo):
    add("images: []", [photo])
    text = add.recipe.read_bytes().decode()
    expected = RECIPE.format(images="images: [test-bread.jpg]").replace("2026-01-01", date.today().isoformat())
    assert text == expected.replace("\n", "\r\n")


@pytest.mark.parametrize("line", ["images: [a.jpg, b.jpg]", "images:\n  - a.jpg\n  - b.jpg", "images:\n- a.jpg\n- b.jpg"])
def test_more_photos_go_to_the_end(add, photo, line):
    (add.images / "test-bread.jpg").write_bytes(b"other")
    names, images = add(line, [photo, photo])
    assert names == ["test-bread-2.jpg", "test-bread-3.jpg"]
    assert images == ["a.jpg", "b.jpg", *names]
    assert (add.images / "test-bread.jpg").read_bytes() == b"other"  # never overwritten


@pytest.mark.parametrize("problem", ["too many", "not a photo", "missing", "no images line"])
def test_nothing_is_written_on_an_error(add, photo, tmp_path, problem):
    (tmp_path / "text.jpg").write_text("no photo")
    line = "servings: 1" if problem == "no images line" else "images: [a.jpg]"
    photos = {
        "too many": [photo] * 5,
        "not a photo": [photo, tmp_path / "text.jpg"],
        "missing": [photo, tmp_path / "gone.jpg"],
        "no images line": [photo],
    }[problem]
    with pytest.raises(ValueError):
        add(line, photos)
    assert list(add.images.iterdir()) == []
    assert "2026-01-01" in add.recipe.read_text(encoding="utf-8")
