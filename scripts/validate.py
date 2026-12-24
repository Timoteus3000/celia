#!/usr/bin/env python3
"""Validate all recipes in cookbook/recipes/.

Errors (exit code 1): broken frontmatter, unknown category or unit, missing or
unknown sections, wrong section order, badly formatted steps, title mismatch,
duplicate titles, unreadable amounts, ingredients that always contain gluten.
Warnings: ingredients that are only safe as labeled gluten-free products,
labeled products whose name normally means gluten, gluten words in the
instructions, oversized images.

parse_recipe() and parse_ingredient() double as the reference parser for the app.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
RECIPES_DIR = ROOT / "cookbook" / "recipes"
IMAGES_DIR = ROOT / "cookbook" / "images"
SCHEMA_DIR = ROOT / "schema"


def load_yaml(name: str):
    return yaml.safe_load((SCHEMA_DIR / name).read_text(encoding="utf-8"))


SCHEMA = json.loads((SCHEMA_DIR / "recipe.schema.json").read_text(encoding="utf-8"))
CATEGORIES: dict = load_yaml("categories.yml")
UNITS: set[str] = set(load_yaml("units.yml"))
UNITS_LOWER = {u.lower() for u in UNITS}
GLUTEN = load_yaml("gluten-flags.yml")

FILENAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*\.md$")
NUM = r"(?:\d+(?:\.\d+)?|\d+/\d+|[½¼¾⅓⅔])"
AMOUNT_RE = re.compile(rf"^{NUM}(?:-{NUM})?$")
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
STEP_RE = re.compile(r"^\d+\. ")
STEP_FORMAT_RE = re.compile(r"^\d+\. \*\*[^*]+\*\* – \S")
GF_RE = re.compile(r"gluten[- ]free", re.IGNORECASE)
NEGATED_GF_RE = re.compile(r"\b(?:not|non)[- ]gluten[- ]free", re.IGNORECASE)
OR_RE = re.compile(r"\s+or\s+", re.IGNORECASE)
SECTIONS = ["Ingredients", "Instructions", "Notes"]  # allowed, in this order
REQUIRED_SECTIONS = ["Ingredients", "Instructions"]
MAX_IMAGE_BYTES = 300 * 1024


@dataclass
class Ingredient:
    raw: str
    amount: str | None
    unit: str | None
    name: str
    note: str | None
    group: str | None
    links: list[str] = field(default_factory=list)


def parse_ingredient(text: str, group: str | None = None) -> Ingredient:
    """Parse '240 ml warm milk, approx. 37 °C' into its parts.

    Format: '<amount> <unit> <name>[, <note>]'. The first comma separates the
    note, so amounts use a decimal point ('1.5'), never a comma.
    """
    links = [m.group(1) for m in WIKILINK_RE.finditer(text)]
    plain = WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), text).strip()
    amount = unit = None
    tokens = plain.split(" ", 1)
    if len(tokens) == 2 and AMOUNT_RE.match(tokens[0]):
        amount, plain = tokens[0], tokens[1]
        tokens = plain.split(" ", 1)
        if len(tokens) == 2 and tokens[0] in UNITS:
            unit, plain = tokens[0], tokens[1]
    name, _, note = plain.partition(",")
    return Ingredient(text, amount, unit, name.strip(), note.strip() or None, group, links)


def split_frontmatter(text: str) -> tuple[dict, str]:
    text = text.lstrip("\ufeff")
    if not text.startswith("---\n"):
        raise ValueError("file must start with '---' frontmatter")
    end = text.find("\n---\n", 3)
    if end == -1:
        raise ValueError("frontmatter is not closed with '---'")
    meta = yaml.safe_load(text[4:end]) or {}
    # YAML turns 2026-11-05 into a date object; the schema expects strings.
    meta = json.loads(json.dumps(meta, default=str))
    return meta, text[end + 5 :]


def parse_recipe(path: Path) -> dict:
    meta, body = split_frontmatter(path.read_text(encoding="utf-8"))
    h1, sections, current, group = None, {}, None, None
    h1_count = 0
    ingredients: list[Ingredient] = []
    for line in body.splitlines():
        if line.startswith("# "):
            h1 = line[2:].strip()
            h1_count += 1
        elif line.startswith("## "):
            current, group = line[3:].strip(), None
            sections[current] = []
        elif current:
            sections[current].append(line)
            if current == "Ingredients":
                if line.startswith("### "):
                    group = line[4:].strip()
                elif line.startswith("- ") and line[2:].strip():
                    ingredients.append(parse_ingredient(line[2:].strip(), group))
    return {
        "slug": path.stem,
        "meta": meta,
        "h1": h1,
        "h1_count": h1_count,
        "sections": sections,
        "ingredients": ingredients,
    }


def _strip_safe(text: str) -> str:
    for safe in GLUTEN["safe_exceptions"]:
        text = re.sub(re.escape(safe), " ", text, flags=re.IGNORECASE)
    return text


def hard_gluten_words(text: str) -> list[str]:
    """Words from contains_gluten found in text (substring match)."""
    cleaned = _strip_safe(text).lower()
    return [w for w in GLUTEN["contains_gluten"] if w.lower() in cleaned]


def label_gluten_words(text: str) -> list[str]:
    """Words from needs_gf_label found in text (whole-word match)."""
    cleaned = _strip_safe(text)
    return [
        w for w in GLUTEN["needs_gf_label"]
        if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", cleaned, flags=re.IGNORECASE)
    ]


def gluten_findings(ing: Ingredient) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) as messages for one ingredient line.

    The name is split into alternatives on ' or '. Each alternative counts as
    labeled if it says 'gluten-free' itself or the note does. 'not gluten-free'
    never counts as a label.
    """
    negated = bool(NEGATED_GF_RE.search(ing.raw))
    note = ing.note or ""
    note_labeled = bool(GF_RE.search(note)) and not negated
    segments = OR_RE.split(ing.name) + ([note] if note else [])
    errors: dict[str, None] = {}
    warnings: dict[str, None] = {}
    line = f"'- {ing.raw}'"
    for seg in segments:
        labeled = not negated and (note_labeled or bool(GF_RE.search(seg)))
        for word in hard_gluten_words(seg):
            if labeled:
                warnings[f"'{word}' normally contains gluten – confirm the gluten-free product: {line}"] = None
            else:
                errors[f"GLUTEN: '{word}' in {line}"] = None
        if not labeled:
            for word in label_gluten_words(seg):
                warnings[f"'{word}' must be labeled gluten-free: {line}"] = None
    return list(errors), list(warnings)


def check_ingredient_format(ing: Ingredient) -> list[str]:
    errors = []
    line = f"'- {ing.raw}'"
    first = ing.raw.split(" ", 1)[0]
    if first[:1].isdigit() and ing.amount is None:
        if "," in first:
            errors.append(f"use a decimal point, not a comma, in {line}")
        elif "–" in first:
            errors.append(f"use a hyphen for ranges ('2-3'), not a dash, in {line}")
        else:
            errors.append(f"cannot read amount in {line}")
    if ing.amount:
        next_word = ing.name.split(" ", 1)[0]
        if ing.unit is None and AMOUNT_RE.match(next_word):
            errors.append(f"mixed numbers are not allowed, write '1.5' instead of '1 ½': {line}")
        if ing.unit is None:
            lowered = next_word.lower()
            if lowered in UNITS_LOWER:
                errors.append(f"unit with wrong spelling in {line} (see schema/units.yml)")
            elif lowered.endswith("s") and (lowered[:-1] in UNITS_LOWER or lowered[:-2] in UNITS_LOWER):
                errors.append(f"use the singular unit in {line} (see schema/units.yml)")
    return errors


def check_sections(recipe: dict) -> list[str]:
    errors = []
    names = list(recipe["sections"])
    for section in REQUIRED_SECTIONS:
        if section not in names:
            errors.append(f"missing section '## {section}'")
    for section in names:
        if section not in SECTIONS:
            errors.append(f"unknown section '## {section}' (allowed: {', '.join(SECTIONS)})")
    known = [s for s in names if s in SECTIONS]
    if known != sorted(known, key=SECTIONS.index):
        errors.append(f"sections must be in this order: {', '.join(SECTIONS)}")
    if recipe["h1_count"] > 1:
        errors.append("only one '# title' heading is allowed")
    steps = [l for l in recipe["sections"].get("Instructions", []) if STEP_RE.match(l)]
    if "Instructions" in recipe["sections"] and not steps:
        errors.append("no numbered steps found under '## Instructions'")
    for step in steps:
        if not STEP_FORMAT_RE.match(step):
            errors.append(f"step must look like '1. **Short title** – …': '{step[:60]}'")
    return errors


def validate(path: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if not FILENAME_RE.match(path.name):
        errors.append("filename must be lowercase ASCII kebab-case, e.g. 'cheese-noodles.md'")
    try:
        recipe = parse_recipe(path)
    except (ValueError, yaml.YAMLError) as exc:
        return [f"cannot parse: {exc}"], []

    meta = recipe["meta"]
    for err in Draft202012Validator(SCHEMA).iter_errors(meta):
        where = ".".join(str(p) for p in err.absolute_path) or "frontmatter"
        errors.append(f"{where}: {err.message}")
    if meta.get("category") and meta["category"] not in CATEGORIES:
        errors.append(f"unknown category '{meta['category']}' (see schema/categories.yml)")
    if meta.get("image"):
        image = IMAGES_DIR / meta["image"]
        if not image.exists():
            errors.append(f"image not found: cookbook/images/{meta['image']}")
        elif image.stat().st_size > MAX_IMAGE_BYTES:
            warnings.append(f"image is {image.stat().st_size // 1024} KB, keep it under 300 KB")
    if recipe["h1"] != meta.get("title"):
        errors.append(f"'# {recipe['h1']}' must match title '{meta.get('title')}'")
    errors.extend(check_sections(recipe))
    if not recipe["ingredients"]:
        errors.append("no ingredients found under '## Ingredients'")

    for ing in recipe["ingredients"]:
        errors.extend(check_ingredient_format(ing))
        hard, soft = gluten_findings(ing)
        errors.extend(hard)
        warnings.extend(soft)
        for link in ing.links:
            if not (RECIPES_DIR / f"{link}.md").exists():
                errors.append(f"link target not found: [[{link}]]")

    for step in recipe["sections"].get("Instructions", []):
        if GF_RE.search(step):
            continue
        for word in hard_gluten_words(step):
            warnings.append(f"'{word}' in the instructions: '{step.strip()[:60]}'")
    return errors, warnings


def main() -> int:
    files = sorted(RECIPES_DIR.glob("*.md"))
    total_errors = total_warnings = 0
    titles: dict[str, str] = {}
    for path in files:
        errors, warnings = validate(path)
        try:
            title = str(parse_recipe(path)["meta"].get("title", "")).strip().lower()
        except (ValueError, yaml.YAMLError):
            title = ""
        if title and title in titles:
            errors.append(f"duplicate title, also used in {titles[title]}")
        elif title:
            titles[title] = path.name
        total_errors += len(errors)
        total_warnings += len(warnings)
        if errors or warnings:
            print(f"\n{path.relative_to(ROOT)}")
            for e in errors:
                print(f"  ✗ {e}")
            for w in warnings:
                print(f"  ! {w}")
    print(f"\n{len(files)} recipes checked: {total_errors} errors, {total_warnings} warnings")
    return 1 if total_errors else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
