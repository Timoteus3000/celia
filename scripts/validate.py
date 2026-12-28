#!/usr/bin/env python3
"""Validate all recipes in cookbook/recipes/.

Errors (exit code 1): broken frontmatter, unknown category or unit, missing or
unknown sections, wrong section order, badly formatted steps, title mismatch,
duplicate titles, unreadable amounts, ingredients that always contain gluten,
broken versions (## Variants), broken {amounts}.
Warnings: ingredients that are only safe as labeled gluten-free products,
labeled products whose name normally means gluten, gluten words in the
instructions, amounts in steps without {}, oversized images.

parse_recipe() and parse_ingredient() double as the reference parser for the app.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field, replace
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
MARK_RE = re.compile(r"\{([^{}]*)\}")  # an amount in a step or ingredient note that the app can recalculate
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
STEP_RE = re.compile(r"^\d+\. ")
STEP_FORMAT_RE = re.compile(r"^\d+\. \*\*[^*]+\*\* – \S")
VARIANT_STEP_RE = re.compile(r"^Step (\d+): (.*)$")
GF_RE = re.compile(r"gluten[- ]free", re.IGNORECASE)
NEGATED_GF_RE = re.compile(r"\b(?:not|non)[- ]gluten[- ]free", re.IGNORECASE)
OR_RE = re.compile(r"\s+or\s+", re.IGNORECASE)
SECTIONS = ["Ingredients", "Instructions", "Variants", "Notes"]  # allowed, in this order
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


@dataclass
class Variant:
    """A version of a recipe for another diet. It only stores the differences."""
    name: str
    diet: list[str] = field(default_factory=list)
    status: str | None = None
    gluten_check: str | None = None
    description: str | None = None
    replace: list[tuple[str, Ingredient]] = field(default_factory=list)
    steps: dict[int, str] = field(default_factory=dict)  # number -> '**Title** – text'
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # lines that could not be read

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")


def parse_variants(lines: list[str]) -> list[Variant]:
    variants: list[Variant] = []
    seen: set[str] = set()
    for line in (raw.strip() for raw in lines):
        if not line:
            continue
        if line.startswith("### "):
            variants.append(Variant(line[4:].strip()))
            seen = set()
            continue
        if not variants:
            variants.append(Variant(""))  # reported as a missing name
        variant = variants[-1]
        text = line.removeprefix("- ")
        key, _, value = (part.strip() for part in text.partition(":"))
        step = VARIANT_STEP_RE.match(text)
        old, arrow, new = (part.strip() for part in value.partition("→"))
        if not line.startswith("- ") or not value:
            variant.problems.append(f"cannot read line '{line[:60]}'")
        elif key in seen:
            variant.problems.append(f"'{key}' is given twice")
        elif step:
            variant.steps[int(step.group(1))] = step.group(2)
            seen.add(key)
        elif key == "Replace" and arrow and old and new:
            variant.replace.append((old, parse_ingredient(new)))
        elif key == "Note":
            variant.notes.append(value)
        elif key == "Diet":
            variant.diet = [diet.strip() for diet in value.split(",")]
            seen.add(key)
        elif key in ("Status", "Gluten check", "Description"):
            setattr(variant, key.lower().replace(" ", "_"), value)
            seen.add(key)
        else:
            variant.problems.append(f"cannot read line '{line[:60]}'")
    return variants


def find_ingredients(ingredients: list[Ingredient], text: str) -> list[int]:
    """Where text ('butter' or '65 g butter') is used.

    The same line can appear in several groups (dough and filling). Different
    amounts are ambiguous, because one replacement can't fit both.
    """
    def full(ing: Ingredient) -> str:
        return " ".join(part for part in (ing.amount, ing.unit, ing.name) if part).lower()

    found = [i for i, ing in enumerate(ingredients) if text.lower() in (ing.name.lower(), full(ing))]
    if not found:
        raise ValueError(f"no ingredient called '{text}'")
    if len({full(ingredients[i]) for i in found}) > 1:
        raise ValueError(f"'{text}' is used with different amounts, add the amount ('65 g butter')")
    return found


def variant_ingredients(recipe: dict, variant: Variant) -> list[tuple[Ingredient, str | None]]:
    """All ingredients of a version, each with the name of what it replaces (or None)."""
    result: list[tuple[Ingredient, str | None]] = [(ing, None) for ing in recipe["ingredients"]]
    for old, new in variant.replace:
        for index in find_ingredients(recipe["ingredients"], old):
            if result[index][1]:
                raise ValueError(f"'{old}' is replaced twice")
            original = recipe["ingredients"][index]
            result[index] = (replace(new, group=original.group), original.name)
    return result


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
        "variants": parse_variants(sections.get("Variants", [])),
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


def check_ingredient(ing: Ingredient) -> tuple[list[str], list[str]]:
    hard, soft = gluten_findings(ing)
    errors = check_ingredient_format(ing) + hard + check_marks(ing.note or "")
    errors += check_no_marks("the name of an ingredient", [ing.name])
    for link in ing.links:
        if not (RECIPES_DIR / f"{link}.md").exists():
            errors.append(f"link target not found: [[{link}]]")
    return errors, soft


def check_step_gluten(steps: list[str]) -> list[str]:
    return [
        f"'{word}' in the instructions: '{step.strip()[:60]}'"
        for step in steps if not GF_RE.search(step)
        for word in hard_gluten_words(step)
    ]


def check_marks(text: str) -> list[str]:
    """Marked amounts look like '{500} ml': only the number is in the brackets."""
    errors = [f"write '{{500}} ml', not '{{{mark}}}'" for mark in MARK_RE.findall(text) if not AMOUNT_RE.match(mark)]
    if re.search(r"[{}]", MARK_RE.sub("", text)):
        errors.append(f"curly bracket without a partner in '{text.strip()[:60]}'")
    return errors


def check_no_marks(where: str, texts: list[str]) -> list[str]:
    return [f"{{}} only works in steps and ingredient notes, not in {where}" for t in texts if re.search(r"[{}]", t)]


def unmarked_amounts(steps: list[str], ingredients: list[Ingredient]) -> list[str]:
    """Steps that repeat the amount of an ingredient without {}, so the app can't recalculate it."""
    amounts = {(ing.amount, ing.unit) for ing in ingredients if ing.amount and ing.unit}
    return [
        f"write '{{{amount}}} {unit}' in the step, so the app can recalculate it: '{step.strip()[:60]}'"
        for step in steps for amount, unit in sorted(amounts)
        if re.search(rf"(?<![\w.{{/-]){re.escape(amount)} {re.escape(unit)}\b", step)
    ]


def check_variant(recipe: dict, variant: Variant) -> tuple[list[str], list[str]]:
    fields = SCHEMA["properties"]
    errors, warnings = list(variant.problems), []
    if not variant.slug:
        errors.append("needs a name: '### Vegan'")
    diets = fields["diet"]["items"]["enum"]
    if not variant.diet:
        errors.append("missing line '- Diet: …'")
    errors += [f"unknown diet '{d}' (allowed: {', '.join(diets)})" for d in variant.diet if d not in diets]
    for name, value, allowed in [
        ("Status", variant.status, fields["status"]["enum"]),
        ("Gluten check", variant.gluten_check, fields["gluten_check"]["enum"]),
    ]:
        if value not in allowed:
            errors.append(f"needs a line '- {name}: …' with one of: {', '.join(allowed)}")
    if not variant.replace:
        errors.append("needs at least one line '- Replace: old ingredient → new ingredient'")
    try:
        ingredients = [ing for ing, _ in variant_ingredients(recipe, variant)]
        warnings += unmarked_amounts(list(variant.steps.values()), ingredients)
    except ValueError as exc:
        errors.append(str(exc))
    errors += check_no_marks("notes and descriptions", [*variant.notes, variant.description or ""])
    for _, ing in variant.replace:
        hard, soft = check_ingredient(ing)
        errors += hard
        warnings += soft
    count = sum(1 for line in recipe["sections"].get("Instructions", []) if STEP_RE.match(line))
    for number, text in variant.steps.items():
        if not 1 <= number <= count:
            errors.append(f"there is no step {number}")
        if not STEP_FORMAT_RE.match(f"{number}. {text}"):
            errors.append(f"step must look like '- Step {number}: **Short title** – …'")
        errors += check_marks(text)
    warnings += check_step_gluten(list(variant.steps.values()))
    return errors, warnings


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
    images = meta.get("images")
    for name in images if isinstance(images, list) else []:
        image = IMAGES_DIR / str(name)
        if not image.is_file():
            errors.append(f"image not found: cookbook/images/{name}")
        elif image.stat().st_size > MAX_IMAGE_BYTES:
            warnings.append(f"{name} is {image.stat().st_size // 1024} KB, add photos with scripts/add_photo.py")
    if recipe["h1"] != meta.get("title"):
        errors.append(f"'# {recipe['h1']}' must match title '{meta.get('title')}'")
    errors.extend(check_sections(recipe))
    if not recipe["ingredients"]:
        errors.append("no ingredients found under '## Ingredients'")

    for ing in recipe["ingredients"]:
        hard, soft = check_ingredient(ing)
        errors.extend(hard)
        warnings.extend(soft)
    steps = recipe["sections"].get("Instructions", [])
    warnings.extend(check_step_gluten(steps))
    warnings.extend(unmarked_amounts(steps, recipe["ingredients"]))
    for step in steps:
        errors.extend(check_marks(step))
    errors.extend(check_no_marks("notes and descriptions", [
        *recipe["sections"].get("Notes", []), str(meta.get("description", "")), str(meta.get("title", ""))]))

    slugs = [variant.slug for variant in recipe["variants"]]
    if len(set(slugs)) != len(slugs):
        errors.append("two versions have the same name")
    if "Variants" in recipe["sections"] and not slugs:
        errors.append("'## Variants' is empty, add a version or remove the section")
    for variant in recipe["variants"]:
        hard, soft = check_variant(recipe, variant)
        errors.extend(f"version '{variant.name}': {message}" for message in hard)
        warnings.extend(f"version '{variant.name}': {message}" for message in soft)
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
