#!/usr/bin/env python3
"""Validate all recipes in cookbook/recipes/.

Errors (exit code 1): broken frontmatter, unknown category or unit, missing or
unknown sections, wrong section order, badly formatted steps, title mismatch,
duplicate titles, unreadable amounts, ingredients that always contain gluten,
ingredients that changed after the gluten check, ingredients that don't fit the diet,
photos with location or camera data, or outside cookbook/images/,
broken versions (## Variants), broken {amounts}.
translations that change a number or a gluten warning, ingredients without a needed "gluten-free" label, gluten words in the instructions,
lines that cannot be read.
Warnings: labeled products whose name normally means gluten, amounts in steps without {}, unused photos,
missing translations.

parse_recipe() and parse_ingredient() double as the reference parser for the app.
"""
from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
RECIPES_DIR = ROOT / "cookbook" / "recipes"
IMAGES_DIR = ROOT / "cookbook" / "images"
SCHEMA_DIR = ROOT / "schema"
CHECKS_FILE = ROOT / "cookbook" / "gluten-checks.json"  # written by confirm_gluten.py


class UniqueKeyLoader(yaml.SafeLoader):
    """Refuses a field that is given twice, where YAML would silently use the last one."""

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
        twice = {str(key) for key in keys if keys.count(key) > 1}
        if twice:
            raise ValueError(f"given twice in the frontmatter: {', '.join(sorted(twice))}")
        return super().construct_mapping(node, deep)


def load_yaml(name: str):
    return yaml.safe_load((SCHEMA_DIR / name).read_text(encoding="utf-8"))


SCHEMA = json.loads((SCHEMA_DIR / "recipe.schema.json").read_text(encoding="utf-8"))
CATEGORIES: dict = load_yaml("categories.yml")
UNITS: set[str] = set(load_yaml("units.yml"))
UNITS_LOWER = {u.lower() for u in UNITS}
GLUTEN = load_yaml("gluten-flags.yml")
DIETS = load_yaml("diet-flags.yml")

FILENAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*\.md$")
NUM = r"(?:\d+(?:\.\d+)?|\d+/\d+|[½¼¾⅓⅔])"
AMOUNT_RE = re.compile(rf"^{NUM}(?:-{NUM})?$")
MARK_RE = re.compile(r"\{([^{}]*)\}")  # an amount in a step or ingredient note that the app can recalculate
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
STEP_RE = re.compile(r"^\d+\. ")
STEP_PARTS_RE = re.compile(r"^\d+\. \*\*([^*]+)\*\* – (.*)$")
STEP_FORMAT_RE = re.compile(r"^\d+\. \*\*[^*]+\*\* – \S")
VARIANT_STEP_RE = re.compile(r"^Step (\d+): (.*)$")
IMAGE_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*\.jpg$")
GF_RE = re.compile(r"gluten(?:[- ]free|frei)", re.IGNORECASE)
# "not certified gluten-free", "without gluten-free label", "gluten-free if you need to"
NEGATED_GF_RE = re.compile(
    r"(?:\b(?:not|non|no|never|without|nicht|kein\w*|ohne|nie|if|preferably|ideally|optionally|maybe|possibly)\b|n['’]t\b)"
    r"[^,.;()]{0,40}gluten(?:[- ]free|frei)|gluten(?:[- ]free|frei)\w*\s+(?:if|when|optional|preferred|falls|wenn)\b",
    re.IGNORECASE)
NO_TRACES_RE = re.compile(
    r"\b(?:without|no|ohne|keine)\b[^,.;()]{0,20}(?:gluten[- ]?(?:trace|spuren)\w*|(?:traces of|spuren von) gluten)", re.IGNORECASE)
TRACES_RE = re.compile(
    r"(?:may contain|might contain|can contain|traces?|kann|spuren)\b[^.;()]{0,60}gluten(?![- ]?fre)|gluten[- ]?(?:traces?|spuren)", re.IGNORECASE)
LACTOSE_FREE_RE = re.compile(r"lactose[- ]free|laktosefrei|minusl", re.IGNORECASE)
FREE_FROM_RE = re.compile(r"\b(?:egg|nut|dairy|milk|lactose|gluten)[- ]free", re.IGNORECASE)
PART_RE = re.compile(r"\s+(?:or|and|with|plus|in|oder|und|mit)\s+", re.IGNORECASE)
SECTIONS = ["Ingredients", "Instructions", "Variants", "Notes"]  # allowed, in this order
REQUIRED_SECTIONS = ["Ingredients", "Instructions"]
MAX_IMAGE_BYTES = 300 * 1024
MEDIA_TYPES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".tif", ".tiff", ".dng", ".mp4", ".mov"}
NOT_SEARCHED = {".git", "node_modules", "dist", ".venv", "venv", "__pycache__", ".obsidian"}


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
    meta = yaml.load(text[4:end], UniqueKeyLoader) or {}
    # YAML turns 2026-11-05 into a date object; the schema expects strings.
    meta = json.loads(json.dumps(meta, default=str))
    return meta, text[end + 5 :]


def parse_recipe(path: Path) -> dict:
    meta, body = split_frontmatter(path.read_text(encoding="utf-8"))
    h1, sections, current, group = None, {}, None, None
    h1_count = 0
    ingredients: list[Ingredient] = []
    unreadable: list[tuple[str, str]] = []  # (line, what to do instead)
    for line in body.splitlines():
        if line.startswith("# "):
            h1 = line[2:].strip()
            h1_count += 1
        elif line.startswith("## "):
            current, group = line[3:].strip(), None
            if current in sections:
                unreadable.append((line, "this section already exists"))
            sections.setdefault(current, [])
        elif current:
            sections[current].append(line)
            if current == "Ingredients":
                if line.startswith("### "):
                    group = line[4:].strip()
                elif line.startswith("- ") and line[2:].strip():
                    ingredients.append(parse_ingredient(line[2:].strip(), group))
                elif line.strip():
                    unreadable.append((line, "ingredient lines start with '- ' and are not indented"))
        elif line.strip():
            unreadable.append((line, "text must be in a section, e.g. '## Notes'"))
    return {
        "slug": path.stem,
        "meta": meta,
        "h1": h1,
        "h1_count": h1_count,
        "sections": sections,
        "ingredients": ingredients,
        "unreadable": unreadable,
        "variants": parse_variants(sections.get("Variants", [])),
    }


def plain_links(text: str) -> str:
    return WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), text)


def parse_steps(lines: list[str]) -> list[dict]:
    steps: list[dict] = []
    for line in lines:
        text = plain_links(line.strip())
        match = STEP_PARTS_RE.match(text)
        if match:
            steps.append({"title": match.group(1), "text": match.group(2)})
        elif text and steps:
            steps[-1]["text"] += f" {text}"
    return steps


def parse_notes(lines: list[str]) -> list[str]:
    notes: list[str] = []
    new_note = True
    for line in lines:
        text = plain_links(line.strip())
        if not text:
            new_note = True
        elif text.startswith("- ") or new_note:
            notes.append(text.removeprefix("- "))
            new_note = False
        else:
            notes[-1] += f" {text}"
    return notes


def plain(text: str) -> str:
    """The same letters and hyphens, however they were typed."""
    return re.sub("[\u2010\u2011\u00ad]", "-", unicodedata.normalize("NFC", text)).replace("\u00a0", " ")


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
    return find_words(cleaned, GLUTEN["needs_gf_label"]) or find_endings(cleaned, GLUTEN["needs_gf_label_endings"])


def gluten_findings(ing: Ingredient) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) as messages for one ingredient line.

    The name is split into parts on 'or', 'and', 'with' ... Each part counts as
    labeled if it says 'gluten-free' itself or the note does. 'not gluten-free'
    never counts as a label.
    """
    raw, name, note = plain(ing.raw), plain(ing.name), plain(ing.note or "")
    negated = bool(NEGATED_GF_RE.search(raw))
    note_labeled = bool(GF_RE.search(note)) and not negated
    segments = PART_RE.split(name) + ([note] if note else [])
    errors: dict[str, None] = {}
    warnings: dict[str, None] = {}
    line = f"'- {ing.raw}'"
    if TRACES_RE.search(NO_TRACES_RE.sub(" ", raw)):
        errors[f"GLUTEN: may contain traces: {line}"] = None
    if re.search(r"\bgluten\b(?![- ]?free)", name, re.IGNORECASE):
        errors[f"GLUTEN: 'gluten' in {line}"] = None
    for seg in segments:
        labeled = not negated and (note_labeled or bool(GF_RE.search(seg)))
        for word in hard_gluten_words(seg):
            if labeled:
                warnings[f"'{word}' normally contains gluten – confirm the gluten-free product: {line}"] = None
            else:
                errors[f"GLUTEN: '{word}' in {line}"] = None
        if not labeled:
            for word in label_gluten_words(seg):
                (warnings if seg is segments[-1] and note else errors)[f"'{word}' must be labeled gluten-free: {line}"] = None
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
    errors += [f"'{line.strip()[:60]}' cannot be read, {why}" for line, why in recipe["unreadable"]]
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


def find_words(text: str, words: list[str]) -> list[str]:
    return [w for w in words if re.search(rf"(?<!\w){re.escape(w)}(?:e?s)?(?!\w)", text, flags=re.IGNORECASE)]


def find_endings(text: str, endings: list[str]) -> list[str]:
    """German words that end like this: 'Gemüsebrühe' for 'brühe'."""
    return [m.group() for e in endings if (m := re.search(rf"\w*{re.escape(e)}(?!\w)", text, flags=re.IGNORECASE))]


def check_diet(diets: list[str], ingredients: list[Ingredient]) -> list[str]:
    """Ingredients that don't fit a diet the recipe claims (see schema/diet-flags.yml)."""
    errors: dict[str, None] = {}
    for ing in ingredients:
        note = plain(ing.note or "")
        pieces = {piece.strip().lower() for piece in note.split(",")}  # "vegan" alone, not "with vegan sauce"
        for part in PART_RE.split(plain(ing.name)) + (PART_RE.split(note) if note else []):
            plant_based = bool(find_words(part, DIETS["plant_based"]) or pieces & set(DIETS["plant_based"]))
            lactose_free = LACTOSE_FREE_RE.search(part) or any(LACTOSE_FREE_RE.fullmatch(piece) for piece in pieces)
            for name, group in DIETS["groups"].items():
                if plant_based and name != "nuts":
                    continue
                text = FREE_FROM_RE.sub(" ", part)
                for phrase in group["ignore"]:
                    text = re.sub(rf"(?<!\w){re.escape(phrase)}s?(?!\w)", " ", text, flags=re.IGNORECASE)
                for word in find_words(text, group["words"]) or find_endings(text, group.get("endings", [])):
                    for diet in group["breaks"]:
                        if diet in diets and not (diet == "lactose-free" and lactose_free):
                            errors[f"'{word}' is not {diet}: '- {ing.raw}' (is it a special product? Then say so in the line)"] = None
    return list(errors)


def load_checks() -> dict[str, list[str]]:
    return json.loads(CHECKS_FILE.read_text(encoding="utf-8")) if CHECKS_FILE.exists() else {}


def checked_lines(ingredients: list[Ingredient], texts: dict[str, list[str]]) -> list[str]:
    """What a gluten check covers: every product and all text, but not how much of it."""
    lines = {
        ", ".join(part for part in (ing.name, ing.note) if part) + "".join(f" [[{link}]]" for link in ing.links)
        for ing in ingredients
    }
    for kind, rows in texts.items():
        lines |= {f"{kind}: {re.sub(r'^(?:- |### |[0-9]+[.] )', '', row.strip())}" for row in rows if row.strip()}
    return sorted(MARK_RE.sub("…", line) for line in lines)


def passed_checks(recipe: dict) -> dict[str, list[str]]:
    """The lines of everything marked as passed: 'crepes' and 'crepes/egg-free'."""
    result = {}
    if recipe["meta"].get("gluten_check") == "passed":
        sections = recipe["sections"]
        result[recipe["slug"]] = checked_lines(recipe["ingredients"], {
            "Text": [str(recipe["meta"].get(key) or "") for key in ("title", "description")],
            "Heading": [line for line in sections.get("Ingredients", []) if line.startswith("### ")],
            "Step": sections.get("Instructions", []),
            "Note": sections.get("Notes", []),
        })
    for variant in recipe["variants"]:
        if variant.gluten_check == "passed":
            try:
                ingredients = [ing for ing, _ in variant_ingredients(recipe, variant)]
            except ValueError:
                continue  # reported by check_variant
            result[f"{recipe['slug']}/{variant.slug}"] = checked_lines(ingredients, {
                "Text": [variant.name, variant.description or ""],
                "Step": list(variant.steps.values()),
                "Note": variant.notes,
            })
    return result


def check_confirmed(recipe: dict, checks: dict[str, list[str]]) -> list[str]:
    """'passed' only counts for the ingredients and text that the owner has confirmed."""
    def short(lines: list[str]) -> str:
        more = f" and {len(lines) - 3} more" if len(lines) > 3 else ""
        return "; ".join(line if len(line) <= 70 else f"{line[:70]}…" for line in lines[:3]) + more or "none"

    errors = []
    for key, lines in passed_checks(recipe).items():
        if key not in checks:
            errors.append(f"gluten check of '{key}' is passed but not confirmed, run: python scripts/confirm_gluten.py")
        elif lines != checks[key]:
            new = [line for line in lines if line not in checks[key]]
            gone = [line for line in checks[key] if line not in lines]
            errors.append(
                f"'{key}' changed after the gluten check (new: {short(new)} | gone: {short(gone)}). Check it and run: python scripts/confirm_gluten.py")
    return errors


def check_links(recipe: dict) -> list[str]:
    """A passed recipe or version can only use base recipes that are passed too."""
    used = {recipe["slug"]: recipe["ingredients"]} if recipe["meta"].get("gluten_check") == "passed" else {}
    for variant in recipe["variants"]:
        if variant.gluten_check == "passed":
            used[f"{recipe['slug']}/{variant.slug}"] = [ing for _, ing in variant.replace]
    errors = []
    for key, ingredients in used.items():
        for link in sorted({link for ing in ingredients for link in ing.links}):
            path = RECIPES_DIR / f"{link}.md"
            if path.exists() and split_frontmatter(path.read_text(encoding="utf-8"))[0].get("gluten_check") != "passed":
                errors.append(f"'{key}' is passed, but uses [[{link}]], which is not")
    return errors


def check_photo(path: Path) -> list[str]:
    """Photos must come from add_photo.py: small and without location or camera data."""
    hint = "add photos with scripts/add_photo.py and delete the original"
    if not IMAGE_NAME_RE.match(path.name):
        return [f"{path.name}: {hint}"]
    errors = []
    if path.stat().st_size > MAX_IMAGE_BYTES:
        errors.append(f"{path.name} is {path.stat().st_size // 1024} KB, {hint}")
    try:
        with Image.open(path) as photo:
            if photo.format != "JPEG":
                errors.append(f"{path.name} is not a normal JPEG, {hint}")
            if photo.getexif() or any(key in photo.info for key in ("exif", "xmp", "photoshop", "comment")):
                errors.append(f"{path.name} contains camera data, maybe your location: {hint}")
    except OSError:
        errors.append(f"{path.name} cannot be read, {hint}")
    return errors


def stray_media(root: Path) -> list[str]:
    """Photos and videos outside cookbook/images/. Only the app icons are allowed."""
    errors = []
    for folder, folders, files in os.walk(root):
        folders[:] = [name for name in folders if name not in NOT_SEARCHED]
        place = Path(folder).relative_to(root).as_posix()
        for name in files:
            kind = Path(name).suffix.lower()
            if kind in MEDIA_TYPES and place != "cookbook/images" and not (place == "app/icons" and kind == ".png"):
                errors.append(f"{place}/{name}: photos only belong in cookbook/images/, add them with scripts/add_photo.py")
    return errors


def check_photos(folder: Path, used: set[str]) -> tuple[list[str], list[str]]:
    files = [path for path in sorted(folder.iterdir()) if path.name != ".gitkeep"]
    errors = [error for path in files for error in check_photo(path)]
    return errors, [f"{path.name} is not used by any recipe" for path in files if path.name not in used]


def check_step_gluten(steps: list[str]) -> list[str]:
    """Only 'gluten-free breadcrumbs' is fine, not every gluten word in a step that says gluten-free."""
    errors = []
    for step in steps:
        text = plain(step)
        if not NEGATED_GF_RE.search(text):
            text = re.sub(r"gluten(?:[- ]free|frei\w*)(?:\s+[\w-]+){0,2}", " ", text, flags=re.IGNORECASE)
        errors += [f"GLUTEN: '{word}' in the instructions: '{step.strip()[:60]}'" for word in hard_gluten_words(text)]
    return errors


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
        errors += check_diet(variant.diet, ingredients)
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
    errors += check_step_gluten(list(variant.steps.values()))
    return errors, warnings


def validate(path: Path, checks: dict[str, list[str]] | None = None) -> tuple[list[str], list[str]]:
    """checks: the confirmed gluten checks, by default from gluten-checks.json."""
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
        if not (IMAGES_DIR / str(name)).is_file():
            errors.append(f"image not found: cookbook/images/{name}")
    if recipe["h1"] != meta.get("title"):
        errors.append(f"'# {recipe['h1']}' must match title '{meta.get('title')}'")
    errors.extend(check_sections(recipe))
    if not recipe["ingredients"]:
        errors.append("no ingredients found under '## Ingredients'")

    for ing in recipe["ingredients"]:
        hard, soft = check_ingredient(ing)
        errors.extend(hard)
        warnings.extend(soft)
    errors.extend(check_diet(meta.get("diet") or [], recipe["ingredients"]))
    errors.extend(check_confirmed(recipe, load_checks() if checks is None else checks))
    steps = recipe["sections"].get("Instructions", [])
    errors.extend(check_step_gluten(steps + [
        line for line in recipe["sections"].get("Ingredients", []) if line.startswith("### ")]))
    errors.extend(check_links(recipe))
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


def check_translations(recipe: dict) -> list[tuple[Path, list[str], list[str]]]:
    """(file, errors, warnings) for every language, see translations.py."""
    import translations  # needs this file itself

    return [
        (translations.translation_path(language, recipe["slug"]), *translations.check_translation(recipe, language))
        for language in translations.LANGUAGES
    ]


def stray_translations(slugs: set[str]) -> list[str]:
    folder = ROOT / "cookbook" / "translations"
    return [f"{path.relative_to(folder).as_posix()} belongs to no recipe" for path in sorted(folder.glob("*/*"))
            if path.suffix != ".md" or path.stem not in slugs]


def main() -> int:
    files = sorted(RECIPES_DIR.glob("*.md"))
    total_errors = total_warnings = 0
    results: list[tuple[Path, list[str], list[str]]] = []
    titles: dict[str, str] = {}
    used_photos: set[str] = set()
    for path in files:
        errors, warnings = validate(path)
        try:
            recipe = parse_recipe(path)
            meta = recipe["meta"]
            title = str(meta.get("title", "")).strip().lower()
            used_photos |= {str(name) for name in meta.get("images") or []}
        except (ValueError, yaml.YAMLError):
            title = ""
        if title and title in titles:
            errors.append(f"duplicate title, also used in {titles[title]}")
        elif title:
            titles[title] = path.name
        results.append((path, errors, warnings))
        if not errors:
            results.extend(check_translations(recipe))
    results.append((IMAGES_DIR, *check_photos(IMAGES_DIR, used_photos)))
    results.append((ROOT, stray_media(ROOT) + stray_translations({path.stem for path in files}), []))
    for path, errors, warnings in results:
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
