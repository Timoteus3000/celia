# App

Read-only website for the cookbook: plain HTML, CSS and JavaScript, no framework and no dependencies. It can be installed as an app and works offline after the first visit. Recipes are edited in Obsidian, not here.

## How recipes get online

On every push to `main`, GitHub Actions validates all recipes, runs `scripts/build_site.py` and publishes `app/dist/` to GitHub Pages. The script writes the recipes to `recipes.json`, which the app loads. A new recipe never needs a change in this folder. If a check fails, the old version stays online.

Only recipes with `status: tested` or `favorite` **and** `gluten_check: passed` are shown by default. Versions for other diets (`## Variants`) need both themselves. Everything else is in separate lists in `recipes.json` (`unchecked`, `unchecked_variants`): it only appears after a tap on "Show untested" and always with a warning. The diet filter opens the first version that meets all selected diets.

Photos are copied to `images/`, and the script makes a small preview of each for the start page (`images/small/`). For offline use, a phone keeps the 200 previews and 50 photos it loaded last (`PHOTO_CACHES` in `sw.js`).

Readers can choose the portions or enter how much of an ingredient they have. The app then recalculates all ingredients and every amount marked with `{}`. The choice is saved on the device for each recipe.

The script also writes an app version into `app.js`: an ID made from the files in this folder. There is nothing to maintain. If it has changed when someone returns to an open app, the app reloads itself once to get the new code. New recipes don't change it.

One-time setup: GitHub repo → Settings → Pages → Source → **GitHub Actions**.

## Files

| File | Contents |
|---|---|
| `index.html` | Page frame with the label reminder |
| `app.js` | Loads `recipes.json`, search, filters, start page and recipe page |
| `theme.js` | System, light and dark theme |
| `style.css` | Design; all colors are at the top |
| `sw.js` | Offline mode: network first, saved copy as fallback. Add new app files to `FILES` |
| `manifest.webmanifest`, `icons/` | Name and icons of the installed app |
| `dist/` | Generated, not in Git |

## Try it locally

```bash
python scripts/build_site.py
python -m http.server 8000 --directory app/dist
```

Then open <http://localhost:8000>.

`python -m pytest scripts` also tests the website, using the Edge (Windows) or Chrome that is already installed.
