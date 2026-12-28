#!/usr/bin/env python3
"""Confirm the gluten checks: python scripts/confirm_gluten.py [<recipe> ...]

`gluten_check: passed` only counts for what you have confirmed here. If an ingredient,
a step or a note changes later, the validator reports it and nothing is published
until you check the recipe again. Changed amounts don't matter.

Only the owner of the cookbook may answer yes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from validate import CHECKS_FILE, RECIPES_DIR, load_checks, parse_recipe, passed_checks


def main(args: list[str]) -> int:
    recipes = [parse_recipe(path) for path in sorted(RECIPES_DIR.glob("*.md"))]
    wanted = {Path(arg).stem for arg in args}
    unknown = wanted - {recipe["slug"] for recipe in recipes}
    if unknown:
        print(f"No recipe called: {', '.join(sorted(unknown))}")
        return 1

    names = {recipe["slug"] for recipe in recipes} | {
        f"{recipe['slug']}/{variant.slug}" for recipe in recipes for variant in recipe["variants"]}
    old = load_checks()
    checks = {key: lines for key, lines in old.items() if key in names}
    open_checks = 0
    for recipe in recipes:
        if wanted and recipe["slug"] not in wanted:
            continue
        for key, lines in passed_checks(recipe).items():
            if checks.get(key) == lines:
                continue
            before = checks.get(key)
            print(f"\n{key}" + ("" if before is None else " has changed"))
            for line in lines:
                if before is None:
                    print(f"  {line}")
                elif line not in before:
                    print(f"  NEW  {line}")
            for line in before or []:
                if line not in lines:
                    print(f"  GONE {line}")
            print("Have you checked that all of this is gluten-free? Type yes: ", end="", flush=True)
            answer = sys.stdin.readline().strip().lower()
            if answer == "yes":
                checks[key] = lines
            else:
                open_checks += 1
                print("\nNot confirmed.")
    if checks != old:
        text = json.dumps(checks, ensure_ascii=False, indent=2, sort_keys=True)
        CHECKS_FILE.write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"\nSaved in cookbook/{CHECKS_FILE.name}")
    print(f"\n{open_checks} checks still open" if open_checks else "\nAll gluten checks are confirmed.")
    return 1 if open_checks else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stdin):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
