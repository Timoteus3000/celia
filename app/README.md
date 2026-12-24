# App

Read-only website for the cookbook: plain HTML, CSS and JavaScript, no framework and no dependencies. It can be installed as an app and works offline after the first visit. Recipes are edited in Obsidian, not here.

## How recipes get online

On every push to `main`, GitHub Actions validates all recipes, runs `scripts/build_site.py` and publishes `app/dist/` to GitHub Pages. The script writes the recipes to `recipes.json`, which the app loads. A new recipe never needs a change in this folder. If a check fails, the old version stays online.

Only recipes with `status: tested` or `favorite` **and** `gluten_check: passed` are published.

One-time setup: GitHub repo → Settings → Pages → Source → **GitHub Actions**.

## Files

| File | Contents |
|---|---|
| `index.html` | Page frame with the label reminder |
| `app.js` | Loads `recipes.json`, search, start page and recipe page |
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
