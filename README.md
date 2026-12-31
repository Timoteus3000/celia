# Celia 🍞🚫

My gluten-free cookbook: my own recipes and AI-generated recipes in Markdown, managed in Obsidian and published as a small website.

## Quick Start

1. Clone the repo and open the `cookbook/` folder in Obsidian as a vault.
2. In Obsidian, enable the **Templates** core plugin and install the **Dataview** community plugin.
3. New recipe: create a file in `cookbook/recipes/` (file name, e.g. `apple-cake.md`) and insert the `recipe` template.
4. Check before committing:

```bash
pip install -r scripts/requirements.txt
python scripts/validate.py
```

5. After you have set `gluten_check: passed`, or changed anything except the amounts in such a recipe, confirm it. Type `yes` only if you checked the packs:

```bash
python scripts/confirm_gluten.py
```

6. Turn on the check before every commit (once per computer). It checks exactly what you commit and stops recipes with errors and original photos:

```bash
git config core.hooksPath .githooks
```

7. Read new German translations and confirm them. Until then, the website says that they have not been checked:

```bash
python scripts/confirm_translation.py de
```

8. Add up to 5 photos to a recipe. The script makes small copies, removes the location, and leaves your originals alone:

```bash
python scripts/add_photo.py apple-cake "C:/path/to/photo.jpg"
```

The first photo is the cover. To change the order, edit `images` in the recipe.

## Structure

| Path | Contents |
|---|---|
| `cookbook/recipes/` | One recipe per file, flat structure, categories in front matter |
| `cookbook/indexes/` | Indexes: A–Z, by category, untested, favorites |
| `cookbook/templates/` | Templates for a recipe and for a version |
| `cookbook/translations/` | Translated texts of the recipes, one folder per language |
| `cookbook/images/` | Photos, named after the recipe |
| `schema/` | Format definition: fields, categories, units, gluten and diet word lists |
| `scripts/validate.py` | Checks all recipes (also runs in GitHub Actions) |
| `scripts/confirm_gluten.py` | Confirms the ingredients behind `gluten_check: passed` |
| `scripts/confirm_translation.py` | Confirms new or changed translations |
| `scripts/add_photo.py` | Shrinks photos and adds them to a recipe |
| `scripts/build_site.py` | Builds the website from the recipes |
| `app/` | The website (search, offline mode, installable), see [app/README.md](app/README.md) |
| `ideas/` | Private plans, only on my computer and not in Git |
| `CLAUDE.md` | Instructions for Claude and other agents |

## Recipe Status

- `status`: `untested` → `tested` → `favorite`
- `gluten_check`: `pending` → `passed` (set only after verifying the ingredients yourself, then run `scripts/confirm_gluten.py`)
- Versions for other diets (`## Variants`, insert the `variant` template) have their own `Status` and `Gluten check`
- Recipes and versions that are `tested` or `favorite` and `passed` appear on the website. All others only appear after a tap on "Show untested", with a warning
- Amounts in steps and ingredient notes are written as `{500} ml`, so the website can recalculate them
- `source`: `own`, `ai`, `web`, `book`, `family`
