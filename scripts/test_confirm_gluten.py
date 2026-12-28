"""Tests for the gluten confirmation. Run: python -m pytest scripts"""
import io
import json

import pytest

import confirm_gluten
import validate
from test_validate import PASSED


@pytest.fixture
def run(tmp_path, monkeypatch):
    """run(answers) -> (exit code, saved checks)."""
    file = tmp_path / "checks.json"
    monkeypatch.setattr(confirm_gluten, "RECIPES_DIR", tmp_path)
    monkeypatch.setattr(confirm_gluten, "CHECKS_FILE", file)
    monkeypatch.setattr(validate, "CHECKS_FILE", file)

    def run(answers, *args):
        monkeypatch.setattr("sys.stdin", io.StringIO(answers))
        code = confirm_gluten.main(list(args))
        return code, json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}

    run.recipe = tmp_path / "cake.md"
    run.recipe.write_text(PASSED, encoding="utf-8")
    return run


def test_only_yes_confirms(run):
    assert run("") == (1, {})  # nobody there to answer
    assert run("y\nno\n") == (1, {})
    code, saved = run("yes\nno\n")
    assert code == 1 and set(saved) == {"cake"}
    code, saved = run("yes\n")
    assert code == 0 and saved["cake/other"] == ["Text: Other", "bananas", "butter, about … tbsp"]
    assert "Step: **Mix** – Mix it." in saved["cake"]
    assert run("")[0] == 0  # nothing left to ask


def test_change_is_shown_and_must_be_confirmed(run, capsys):
    run("yes\nyes\n")
    run.recipe.write_text(PASSED.replace("- 2 eggs", "- 2 eggs\n- 5 g new powder"), encoding="utf-8")
    code, saved = run("no\nno\n")
    assert code == 1 and "new powder" not in saved["cake"]
    assert "NEW  new powder" in capsys.readouterr().out


def test_unknown_recipe_and_deleted_recipe(run):
    assert run("yes\n", "bread")[0] == 1
    run("yes\nyes\n")
    run.recipe.unlink()
    assert run("") == (0, {})
