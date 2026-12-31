#!/usr/bin/env python3
"""Confirm translations: python scripts/confirm_translation.py <language> [<recipe> ...]

Shows every new or changed translation next to the English text. Until you confirm
them, the website shows a note that the translation has not been checked.

Only the owner of the cookbook may answer yes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import translations
from validate import RECIPES_DIR, parse_recipe


def main(args: list[str]) -> int:
    if not args or args[0] not in translations.LANGUAGES:
        print(f"Usage: python scripts/confirm_translation.py <{'|'.join(translations.LANGUAGES)}> [<recipe> ...]")
        return 1
    language, wanted = args[0], {Path(arg).stem for arg in args[1:]}
    recipes = {path.stem: parse_recipe(path) for path in sorted(RECIPES_DIR.glob("*.md"))}
    unknown = wanted - set(recipes)
    if unknown:
        print(f"No recipe called: {', '.join(sorted(unknown))}")
        return 1

    old = translations.load_translation_checks()
    checks = {key: ids for key, ids in old.items() if key.partition("/")[2] in recipes}
    still_open = 0
    for slug, recipe in recipes.items():
        if wanted and slug not in wanted:
            continue
        key = f"{language}/{slug}"
        pairs = translations.pair_ids(recipe, translations.load_translation(language, slug))
        new = [pair for pair_id, pair in pairs.items() if pair_id not in checks.get(key, [])]
        if not new:
            if key in checks:
                checks[key] = sorted(pairs)  # forget translations that are gone
            continue
        errors, _ = translations.check_translation(recipe, language)
        if errors:
            print(f"\n{key} has errors, run: python scripts/validate.py")
            still_open += 1
            continue
        print(f"\n=== {key} ===")
        for english, translated in new:
            print(f"\n  {english}\n  → {translated}")
        print(f"\nAre these {len(new)} translations correct? Type yes: ", end="", flush=True)
        if sys.stdin.readline().strip().lower() == "yes":
            checks[key] = sorted(pairs)
        else:
            still_open += 1
            print("\nNot confirmed.")
    if checks != old:
        text = json.dumps(checks, ensure_ascii=False, indent=2, sort_keys=True)
        translations.CHECKS_FILE.write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"\nSaved in cookbook/{translations.CHECKS_FILE.name}")
    print(f"\n{still_open} recipes still open" if still_open else "\nAll translations are confirmed.")
    return 1 if still_open else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stdin):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
