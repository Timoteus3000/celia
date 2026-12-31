# CLAUDE.md

Instructions for Claude and other AI agents working in this repository.

## What this is

A personal gluten-free cookbook. Recipes are Markdown files in an Obsidian vault (`cookbook/`). A static website (`app/`) shows them to friends, and an editor may follow later, so the format must stay strictly machine-readable. Gluten safety matters more than anything else in this repo.

## Layout

- `cookbook/recipes/` – one recipe per file, flat, no subfolders. Categories live in frontmatter, never in folders.
- `cookbook/templates/recipe.md` – the canonical recipe template. Follow it exactly.
- `cookbook/templates/variant.md` – the template for one version (`## Variants`).
- `cookbook/images/` – photos, named after the recipe file (`cinnamon-rolls.jpg`, `cinnamon-rolls-2.jpg`), about 150 KB each. Only add them with `scripts/add_photo.py`.
- `cookbook/indexes/` – Obsidian overview notes (Dataview queries). Don't edit unless asked.
- `cookbook/.obsidian/` – Obsidian settings. Never edit.
- `schema/` – source of truth for the format:
  - `recipe.schema.json` – allowed frontmatter fields and values
  - `categories.yml` – category slugs and display names
  - `units.yml` – allowed units
  - `gluten-flags.yml` – ingredients that contain gluten or need a "gluten-free" label
  - `diet-flags.yml` – ingredients that don't fit a diet. A recipe that claims the diet anyway is an error
- `cookbook/gluten-checks.json` – the ingredients, steps and notes that the owner has confirmed for every `passed`. Written by `scripts/confirm_gluten.py`, never edit it.
- `scripts/validate.py` – validates every recipe. Its ingredient parser is the reference implementation for the app; `scripts/test_validate.py` pins its behavior (`python -m pytest scripts`).
- `scripts/confirm_gluten.py` – shows what is new or has changed in every `passed` recipe (ingredients, steps, notes, descriptions, not amounts), and asks the owner to confirm it. Until then the validator reports an error and nothing is published.
- `cookbook/translations/<language>/` – one file per recipe with the translated texts, see "Translations".
- `cookbook/translation-checks.json` – the translations the owner has confirmed. Written by `scripts/confirm_translation.py`, never edit it.
- `scripts/translations.py` – reads and checks the translations. `scripts/confirm_translation.py de` shows new translations and asks the owner to confirm them. Until then the website shows a note.
- `ideas/` – private plans for later (more languages, Impressum). Ignored by Git and only on the owner's computer: never commit it, and never quote it in files that are committed.
- `scripts/add_photo.py` – `python scripts/add_photo.py <recipe> <photo> …` shrinks photos, removes location and camera data and adds them to the recipe. Never commit an original photo: the repo is public. `.gitignore`, the validator and `.githooks/pre-commit` block them.
- `scripts/build_site.py` – exports the recipes to `recipes.json` and builds the website into `app/dist/` (generated, never edit). Only `tested`/`favorite` recipes with `gluten_check: passed` go into `recipes`, and each version needs both itself. All others go into `unchecked` / `unchecked_variants`: the app hides them by default and always shows them with a warning. Never mix the two or remove a warning.
- `app/` – the website: plain HTML, CSS and JavaScript, no framework, no dependencies. `scripts/test_site.py` tests it in a real browser. See `app/README.md`.

## Recipe format

- **Filename**: lowercase ASCII kebab-case slug of the title (`cheese-noodles.md`, `apple-streusel-cake.md`). Leave "gluten-free" out of titles and filenames, since every recipe here is. The filename is the recipe's permanent ID; don't rename files without asking.
- **Frontmatter**: only fields from `schema/recipe.schema.json`. Times are integers in minutes. `category` must be a slug from `categories.yml`. `images` lists up to 5 photos, the first one is the cover. Tags are lowercase ASCII, no spaces, hyphens allowed.
- **Body**, in this order:
  1. `# <title>` – must match the `title` field exactly.
  2. `## Ingredients` – a bullet list. Optional `### Subgroup` headings (e.g. `### Dough`, `### Filling`).
  3. `## Instructions` – a numbered list, each step starting with a bold short title: `1. **Knead the dough** – …`
  4. `## Variants` – optional: versions for other diets, see below.
  5. `## Notes` – optional: tips, variations, storage, gluten notes.
- **Ingredient lines**: `- <amount> <unit> <name>[, <note>]`
  - amount: `240`, `1.5`, `½`, `1/2`, or a range `2-3` (hyphen); omit for "to taste" items. Use a decimal point, never a comma (the comma starts the note), and no mixed numbers (`1.5`, not `1 ½`)
  - unit: only from `units.yml`, singular (`2 slice`, not `2 slices`); omit for countable items (`- 2 eggs`)
  - examples: `- 360 g gluten-free flour blend for bread`, `- 1 egg, size M`, `- Salt, to taste`
  - amounts in the note that depend on the portions go in `{}`: `- 260 g black beans, about {1} can`
  - every line starts with `- ` without indentation; anything else is an error, because it would be missing in the checks and on the website
  - links to base recipes are allowed: `- 500 g [[bread-flour-blend|Bread flour blend]]`
- **Amounts in steps**: put every number that depends on the portions in `{}`, without the unit, so the app can recalculate it: `Add {500} ml water and divide between {4} bowls`. Don't mark times, temperatures, sizes, stove levels or amounts per portion. Not allowed in `## Notes`, `- Note:` or descriptions, which are never recalculated.
- **Versions** (`## Variants`): one `### <name>` per version (`### Vegan`). It stores only the differences to the original, one per line. Template: `cookbook/templates/variant.md`.
  - Required: `- Diet: …` (all diets the version meets, comma-separated), `- Status: …`, `- Gluten check: …` and at least one `- Replace: <old ingredient> → <new ingredient line>`.
  - The old ingredient is its name without the note (`eggs`). If it is used with different amounts, add the amount (`65 g butter`). Every replaced line shows the full new line, including the amount.
  - Optional: `- Step 5: **Short title** – …` replaces that step, `- Description: …` replaces the description, `- Note: …` adds a note (repeatable).
- Everything in this repo is in **English**, except `cookbook/translations/` and `app/lang/`: recipe content, code, frontmatter keys, enum values, docs and commit messages.

## Gluten-free rules (non-negotiable)

- Never use ingredients from `contains_gluten` in `gluten-flags.yml` (wheat, spelt, rye, barley, malt, couscous, bulgur, seitan, …).
- Ingredients from `needs_gf_label` (oats, soy sauce, broth, baking powder, pasta, …) must say "gluten-free" in the line: `- 2 tbsp soy sauce, gluten-free (e.g. tamari)`.
- Buckwheat is gluten-free despite its name.
- Replacements in versions name a **real product** sold in Germany (`Beyond Meat veganes Hack`), not a generic one (`plant-based mince`). Look it up first: never use a product that says it may contain traces of gluten, and only write "gluten-free" if the maker or a shop says so.
- If you're unsure whether something is safe, say so in `## Notes` and leave `gluten_check: pending`.
- **Only the owner** sets `gluten_check: passed` or `status: tested` / `favorite`, also for versions (`Gluten check:`, `Status:`). Never change these fields yourself, and never answer `scripts/confirm_gluten.py` with yes unless the owner has told you in this conversation that they checked these ingredients. If any text of a `passed` recipe changes, tell the owner that it needs a new confirmation.
- A missing "gluten-free" label is an error, and so is every product that may contain traces of gluten. "Not gluten-free" or "gluten-free if needed" is no label.
- A `passed` recipe can only link to base recipes that are `passed` too.
- The word lists can never be complete: always check an ingredient yourself, also when the validator is silent.

## Translations

- English is the original. German (`de`) is the first translation: "du" form, product names stay as they are.
- `cookbook/translations/de/<recipe>.md` holds pairs: the exact English text as `> …`, an empty line, then the translation. Ingredients are written without amount and unit (`> butter, melted`), steps with their bold title but without the number.
- Keep every number, every `{}` amount and every "gluten-free" or trace warning. In the text write `1,5`, but keep `{1.5}` as it is: the app formats it. The validator checks this, and also gluten words and diets in the translation.
- When you create or change a recipe, translate the new texts too and remove old pairs. A missing translation is only a warning: the website then shows the English text.
- **Only the owner** confirms translations. Never answer `scripts/confirm_translation.py` with yes unless the owner has told you in this conversation that they read them.
- App texts: write the English text in `t("…")` in `app.js` and add it to `app/lang/de.js`.

## Recipes you create

- Set `source: ai`, `ai_model: <your model id>` (e.g. `claude-opus-5-5`), `status: untested`, `gluten_check: pending`, `created` and `updated` to today.
- Search `cookbook/recipes/` for the same or a very similar dish first. If one exists, ask whether to improve it or add a variant.
- Be realistic about gluten-free baking: yeast doughs need a GF bread flour blend plus a binder (psyllium or xanthan). Mention known quirks (sticky dough, less rise) in the notes.

## When editing existing recipes

- Update `updated` to today.
- Keep the owner's wording in `## Notes`; add, don't rewrite, unless asked.

## Workflow

- Run `python scripts/validate.py` (and `python -m pytest scripts` after changing a script or the website) before you finish. Fix all errors; report warnings to the owner.
- Don't commit or push unless asked. Commit message style: `recipe: add cinnamon-rolls`, `recipe: fix baking time in brownies`, `schema: add category drink`, `app: …`.
- Schema changes (new field, category, unit) must update the schema files, the template, the validator and this file together. Ask before making them.
