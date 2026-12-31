"""Translations of the recipes: cookbook/translations/<language>/<recipe>.md

A file is a list of pairs: the English text as a quote, below it the translation.

    > butter, melted, plus a little for the pan

    Butter, geschmolzen, etwas mehr für die Pfanne

Only text is translated. Amounts, units, times, diets and checks always come from the
recipe. If the English text changes, its translation no longer fits and the website
shows the English text until it is translated again.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from validate import (
    GF_RE, MARK_RE, NO_TRACES_RE, ROOT, TRACES_RE, Ingredient, Variant, check_diet, check_marks, check_no_marks,
    check_step_gluten, gluten_findings, hard_gluten_words, parse_ingredient, parse_notes, parse_steps, plain,
    variant_ingredients,
)

TRANSLATIONS_DIR = ROOT / "cookbook" / "translations"
CHECKS_FILE = ROOT / "cookbook" / "translation-checks.json"  # written by confirm_translation.py
LANGUAGES = {"de": "German"}  # English is the original

NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?|[½¼¾⅓⅔]")
STEP_FORMAT_RE = re.compile(r"^\*\*[^*]+\*\* – \S")


def translation_path(language: str, slug: str) -> Path:
    return TRANSLATIONS_DIR / language / f"{slug}.md"


def parse_translation(text: str) -> dict[str, str]:
    """English text -> translation."""
    pairs: dict[str, str] = {}
    english = None
    for line in filter(None, (raw.strip() for raw in text.lstrip("\ufeff").splitlines())):
        if line.startswith("> "):
            if english is not None:
                raise ValueError(f"no translation below '{english[:60]}'")
            english = line[2:].strip()
            if english in pairs:
                raise ValueError(f"translated twice: '{english[:60]}'")
        elif english is None:
            raise ValueError(f"no English text ('> …') above '{line[:60]}'")
        else:
            pairs[english] = line
            english = None
    if english is not None:
        raise ValueError(f"no translation below '{english[:60]}'")
    return pairs


def load_translation(language: str, slug: str) -> dict[str, str]:
    path = translation_path(language, slug)
    return parse_translation(path.read_text(encoding="utf-8")) if path.exists() else {}


def product(ing: Ingredient) -> str:
    return ", ".join(part for part in (ing.name, ing.note) if part)


def step_text(step: dict) -> str:
    return f"**{step['title']}** – {step['text']}"


def variant_steps(variant: Variant) -> dict[int, dict]:
    return {number: step for number, text in variant.steps.items() for step in parse_steps([f"{number}. {text}"])}


def recipe_texts(recipe: dict) -> dict[str, str]:
    """Every text to translate, in reading order -> its kind."""
    meta, sections = recipe["meta"], recipe["sections"]
    texts: list[tuple[str, str]] = [("text", str(meta.get(key) or "")) for key in ("title", "description")]
    texts += [("text", str(meta.get("servings_unit") or "servings")), ("text", str(meta.get("source_detail") or ""))]
    for ing in recipe["ingredients"]:
        texts += [("text", ing.group or ""), ("ingredient", product(ing))]
    texts += [("step", step_text(step)) for step in parse_steps(sections.get("Instructions", []))]
    for variant in recipe["variants"]:
        texts += [("text", variant.name), ("text", variant.description or "")]
        texts += [("ingredient", product(ing)) for _, ing in variant.replace]
        texts += [("step", step_text(step)) for step in variant_steps(variant).values()]
        texts += [("note", note) for note in parse_notes([f"- {note}" for note in variant.notes])]
    texts += [("note", note) for note in parse_notes(sections.get("Notes", []))]
    result: dict[str, str] = {}
    for kind, text in texts:
        if text:
            result.setdefault(text, kind)
    return result


def numbers(text: str) -> Counter:
    return Counter(number.replace(",", ".") for number in NUMBER_RE.findall(text))


def warns_of_traces(text: str) -> bool:
    return bool(TRACES_RE.search(NO_TRACES_RE.sub(" ", plain(text))))


def check_pair(kind: str, english: str, translated: str) -> list[str]:
    """A translation must keep every number and everything about gluten."""
    errors = []
    if numbers(english) != numbers(translated):
        wrong = (numbers(english) - numbers(translated)) + (numbers(translated) - numbers(english))
        errors.append(f"different numbers ({', '.join(wrong)})")
    if Counter(MARK_RE.findall(english)) != Counter(MARK_RE.findall(translated)):
        errors.append("different {amounts}")
    if len(GF_RE.findall(plain(english))) != len(GF_RE.findall(plain(translated))):
        errors.append("'gluten-free' is missing or added")
    if warns_of_traces(english) != warns_of_traces(translated):
        errors.append("the warning about gluten traces is missing or added")
    if hard_gluten_words(translated) and not hard_gluten_words(english):
        errors.append(f"GLUTEN: '{hard_gluten_words(translated)[0]}' is not in the English text")
    if kind == "ingredient":
        errors += gluten_findings(parse_ingredient(translated))[0]
    if kind == "step":
        errors += check_step_gluten([translated])
        if not STEP_FORMAT_RE.match(translated):
            errors.append("a step must look like '**Short title** – …'")
    if kind in ("ingredient", "step"):
        errors += check_marks(translated)
        if kind == "ingredient":
            errors += check_no_marks("the name of an ingredient", [translated.partition(",")[0]])
    else:
        errors += check_no_marks("notes and other texts", [translated])
    return [f"'{translated[:60]}': {error}" for error in errors]


def check_translation(recipe: dict, language: str) -> tuple[list[str], list[str]]:
    """Errors stop the website from being built, missing translations are only a warning."""
    try:
        pairs = load_translation(language, recipe["slug"])
    except ValueError as exc:
        return [str(exc)], []
    texts = recipe_texts(recipe)
    errors = [error for text, kind in texts.items() if text in pairs for error in check_pair(kind, text, pairs[text])]

    def translated(ingredients: list[Ingredient]) -> list[Ingredient]:
        return [parse_ingredient(pairs.get(product(ing), product(ing))) for ing in ingredients]

    errors += check_diet(recipe["meta"].get("diet") or [], translated(recipe["ingredients"]))
    for variant in recipe["variants"]:
        try:
            ingredients = [ing for ing, _ in variant_ingredients(recipe, variant)]
        except ValueError:
            continue  # reported by validate.py
        errors += check_diet(variant.diet, translated(ingredients))
    missing = [text for text in texts if text not in pairs]
    unused = [text for text in pairs if text not in texts]
    warnings = []
    if missing:
        warnings.append(f"{len(missing)} of {len(texts)} texts are not translated: '{missing[0][:60]}'")
    if unused:
        warnings.append(f"{len(unused)} translations fit no text of the recipe anymore: '{unused[0][:60]}'")
    return list(dict.fromkeys(errors)), warnings


# --- Confirmed by the owner ------------------------------------------------


def pair_ids(recipe: dict, pairs: dict[str, str]) -> dict[str, tuple[str, str]]:
    """A short ID for each translation in use. It changes with either text."""
    return {
        hashlib.sha256(f"{text}\n{pairs[text]}".encode()).hexdigest()[:12]: (text, pairs[text])
        for text in recipe_texts(recipe) if text in pairs
    }


def load_translation_checks() -> dict[str, list[str]]:
    return json.loads(CHECKS_FILE.read_text(encoding="utf-8")) if CHECKS_FILE.exists() else {}


# --- For the website -------------------------------------------------------


def export_translation(recipe: dict, language: str, checks: dict[str, list[str]]) -> dict | None:
    """The translated texts, in the same order as in the export of the recipe."""
    pairs = load_translation(language, recipe["slug"])
    if not pairs:
        return None
    meta, sections = recipe["meta"], recipe["sections"]

    def tr(text: str) -> str:
        return pairs.get(text, text)

    def ingredient(ing: Ingredient) -> dict:
        new = parse_ingredient(tr(product(ing)))
        return {key: value for key, value in (("name", new.name), ("note", new.note), ("group", tr(ing.group or ""))) if value}

    def step(original: dict) -> dict:
        return parse_steps([f"1. {tr(step_text(original))}"])[0]

    steps = [step(original) for original in parse_steps(sections["Instructions"])]
    versions = {}
    for variant in recipe["variants"]:
        ingredients = []
        for original, (ing, replaces) in zip(recipe["ingredients"], variant_ingredients(recipe, variant)):
            ingredients.append({**ingredient(ing), **({"replaces": ingredient(original)["name"]} if replaces else {})})
        changed = {number - 1: step(new) for number, new in variant_steps(variant).items()}
        versions[variant.slug] = {
            "name": tr(variant.name),
            "ingredients": ingredients,
            "steps": [changed.get(i, original) for i, original in enumerate(steps)],
            "notes": [tr(note) for note in parse_notes([f"- {note}" for note in variant.notes])],
            **({"description": tr(variant.description)} if variant.description else {}),
        }
    fields = {key: tr(str(meta[key])) for key in ("title", "description", "servings_unit", "source_detail") if meta.get(key)}
    return {
        **fields,
        "ingredients": [ingredient(ing) for ing in recipe["ingredients"]],
        "steps": steps,
        "notes": [tr(note) for note in parse_notes(sections.get("Notes", []))],
        **({"versions": versions} if versions else {}),
        "missing": sum(text not in pairs for text in recipe_texts(recipe)),
        "checked": set(pair_ids(recipe, pairs)) <= set(checks.get(f"{language}/{recipe['slug']}", [])),
    }
