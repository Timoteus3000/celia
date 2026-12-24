// Celia: shows the recipes from recipes.json (written by scripts/build_site.py).
const REFRESH_AFTER_MS = 60_000;

const main = document.getElementById("main");
const state = { data: null, json: "", stale: false, loadedAt: 0, query: "", category: "", listScroll: 0 };
const ticked = new Map(); // slug -> Set of ingredient positions

// --- Helpers -------------------------------------------------------------

/** Create an element. Text is never parsed as HTML. */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key in el) el[key] = value;
    else el.setAttribute(key, value);
  }
  el.append(...children.flat().filter((child) => child != null && child !== ""));
  return el;
}

/** Lowercase and drop accents, so "crepe" finds "crêpe". */
const normalize = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Turn **bold** into <strong>. */
const inline = (text) =>
  text.split(/\*\*(.+?)\*\*/).map((part, i) => (i % 2 ? h("strong", {}, part) : part));

const totalTime = (r) => (r.prep_time ?? 0) + (r.cook_time ?? 0) + (r.rest_time ?? 0);

function duration(minutes) {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return [hours && `${hours} h`, rest && `${rest} min`].filter(Boolean).join(" ");
}

const capitalize = (text) => text[0].toUpperCase() + text.slice(1);

const image = (recipe, props = {}) =>
  recipe.image && h("img", { src: `images/${encodeURIComponent(recipe.image)}`, alt: "", ...props });

// --- Data ----------------------------------------------------------------

async function load() {
  state.loadedAt = Date.now();
  try {
    const response = await fetch("recipes.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`recipes.json: ${response.status}`);
    const json = await response.text();
    const stale = response.headers.has("X-From-Cache"); // set by sw.js
    if (json === state.json && stale === state.stale) return;
    const data = JSON.parse(json);
    for (const recipe of data.recipes) {
      recipe.titleIndex = normalize(recipe.title);
      recipe.searchIndex = normalize(
        [
          recipe.title,
          recipe.description,
          data.categories[recipe.category],
          ...(recipe.tags ?? []),
          ...(recipe.diet ?? []),
          ...recipe.ingredients.map((i) => i.name),
        ].join(" "),
      );
    }
    Object.assign(state, { data, json, stale });
  } catch (error) {
    console.error(error);
    if (state.data && state.stale) return;
    state.stale = true;
  }
  render({ keepScroll: true });
}

function search() {
  const words = normalize(state.query).split(/\s+/).filter(Boolean);
  const inTitle = (r) => words.every((word) => r.titleIndex.includes(word));
  const found = state.data.recipes.filter(
    (r) =>
      (!state.category || r.category === state.category) &&
      words.every((word) => r.searchIndex.includes(word)),
  );
  return words.length ? [...found.filter(inTitle), ...found.filter((r) => !inTitle(r))] : found;
}

// --- Start page ----------------------------------------------------------

function card(recipe) {
  const time = totalTime(recipe);
  return h("li", {},
    h("a", { className: "card", href: `#/recipe/${recipe.slug}` },
      image(recipe, { loading: "lazy" }),
      h("div", { className: "card-text" },
        h("span", { className: "category" }, state.data.categories[recipe.category]),
        h("h2", {}, recipe.title),
        recipe.description && h("p", {}, recipe.description),
        h("span", { className: "meta" },
          [time && duration(time), recipe.difficulty && capitalize(recipe.difficulty)].filter(Boolean).join(" · ")),
      ),
    ),
  );
}

function listPage() {
  const results = h("ul", { className: "cards" });
  const count = h("p", { className: "count", role: "status" });
  const used = new Set(state.data.recipes.map((r) => r.category));
  const categories = [["", "All"], ...Object.entries(state.data.categories).filter(([slug]) => used.has(slug))];
  if (!used.has(state.category)) state.category = "";

  const chips = categories.map(([slug, name]) =>
    h("button", {
      type: "button",
      className: "chip",
      onclick: () => {
        state.category = slug;
        update();
      },
    }, name));

  function update() {
    chips.forEach((chip, i) => chip.setAttribute("aria-pressed", categories[i][0] === state.category));
    const found = search();
    results.replaceChildren(...found.map(card));
    count.textContent = found.length
      ? `${found.length} ${found.length === 1 ? "recipe" : "recipes"}`
      : "No recipes found. Try a different word or category.";
  }
  update();

  return [
    h("h1", { tabIndex: -1 }, "Gluten-free recipes"),
    h("input", {
      type: "search",
      className: "search",
      placeholder: "Search recipes or ingredients",
      "aria-label": "Search recipes or ingredients",
      autocomplete: "off",
      value: state.query,
      oninput: (event) => {
        state.query = event.target.value;
        update();
      },
    }),
    h("div", { className: "chips", role: "group", "aria-label": "Category" }, chips),
    count,
    results,
  ];
}

// --- Recipe page ---------------------------------------------------------

function ingredientList(recipe) {
  const ticks = ticked.get(recipe.slug) ?? new Set();
  ticked.set(recipe.slug, ticks);
  const published = new Set(state.data.recipes.map((r) => r.slug));
  const nodes = [];
  let group;
  let list;

  recipe.ingredients.forEach((item, i) => {
    if (!list || item.group !== group) {
      group = item.group;
      list = h("ul", { className: "ingredients" });
      nodes.push(group ? h("h3", {}, group) : "", list);
    }
    const amount = [item.amount?.replace("-", "–"), item.unit].filter(Boolean).join(" ");
    const link = item.links?.find((slug) => published.has(slug));
    list.append(
      h("li", {},
        h("label", {},
          h("input", {
            type: "checkbox",
            checked: ticks.has(i),
            onchange: (event) => (event.target.checked ? ticks.add(i) : ticks.delete(i)),
          }),
          h("span", {},
            amount && h("strong", {}, amount), amount && " ",
            link ? h("a", { href: `#/recipe/${link}` }, item.name) : item.name,
            item.note && h("span", { className: "note" }, `, ${item.note}`)),
        ),
      ),
    );
  });
  return nodes;
}

const SOURCES = {
  own: "Own recipe",
  ai: "Created with AI, then cooked and tested",
  web: "From the web",
  book: "From a book",
  family: "Family recipe",
};

function recipePage(recipe) {
  const facts = [
    ["Makes", `${recipe.servings} ${recipe.servings_unit ?? "servings"}`],
    ["Prep", duration(recipe.prep_time ?? 0)],
    ["Cook", duration(recipe.cook_time ?? 0)],
    ["Rest", duration(recipe.rest_time ?? 0)],
    ["Difficulty", capitalize(recipe.difficulty ?? " ").trim()],
    ["Diet", (recipe.diet ?? []).map(capitalize).join(", ")],
  ].filter(([, value]) => value);

  return [
    h("a", { className: "back", href: "#/" }, "← All recipes"),
    h("article", {},
      h("span", { className: "category" }, state.data.categories[recipe.category]),
      h("h1", { tabIndex: -1 }, recipe.title),
      recipe.description && h("p", { className: "lead" }, recipe.description),
      image(recipe, { className: "photo" }),
      h("dl", { className: "facts" }, facts.map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value)))),
      h("div", { className: "columns" },
        h("section", { className: "panel" }, h("h2", {}, "Ingredients"), ingredientList(recipe)),
        h("section", {},
          h("h2", {}, "Instructions"),
          h("ol", { className: "steps" },
            recipe.steps.map((step) => h("li", {}, h("h3", {}, step.title), h("p", {}, inline(step.text))))),
          recipe.notes.length > 0 && [
            h("h2", {}, "Notes"),
            h("ul", { className: "notes" }, recipe.notes.map((note) => h("li", {}, inline(note)))),
          ]),
      ),
      h("p", { className: "source" },
        [SOURCES[recipe.source], recipe.source_detail, `Updated ${recipe.updated}`].filter(Boolean).join(" · ")),
    ),
  ];
}

// --- Pages ---------------------------------------------------------------

function messagePage(title, text, action) {
  return [h("h1", { tabIndex: -1 }, title), h("p", {}, text), action];
}

const currentSlug = () => location.hash.match(/^#\/recipe\/([a-z0-9-]+)$/)?.[1];

function render({ keepScroll = false } = {}) {
  const scroll = window.scrollY;
  const slug = currentSlug();
  const recipe = state.data?.recipes.find((r) => r.slug === slug);
  let page;

  if (!state.data) {
    page = messagePage("Recipes could not be loaded", "Check your internet connection and try again.",
      h("button", { type: "button", className: "chip", onclick: load }, "Try again"));
  } else if (!slug) {
    page = listPage();
  } else if (recipe) {
    page = recipePage(recipe);
  } else {
    page = messagePage("Recipe not found", "It may have been removed from the cookbook.",
      h("a", { href: "#/" }, "Show all recipes"));
  }

  const notice = state.data && state.stale &&
    h("p", { className: "stale", role: "status" },
      "The latest recipes could not be loaded. You are seeing the copy saved on this device.");
  main.replaceChildren(...[notice, page].flat().filter(Boolean));
  document.title = recipe ? `${recipe.title} – Celia` : "Celia – Gluten-free cookbook";
  window.scrollTo(0, keepScroll ? scroll : slug ? 0 : state.listScroll);
}

// Remember where the list was, so "back" returns to the same place.
history.scrollRestoration = "manual";
let onList = !currentSlug();
window.addEventListener("scroll", () => {
  if (onList && !currentSlug()) state.listScroll = window.scrollY;
}, { passive: true });

window.addEventListener("hashchange", () => {
  onList = false;
  render();
  onList = !currentSlug();
  main.querySelector("h1")?.focus({ preventScroll: true });
});

// An installed app can stay open for days: look for changes when it is used again.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && Date.now() - state.loadedAt > REFRESH_AFTER_MS) load();
});

load();
navigator.serviceWorker?.register("sw.js").catch(console.error);
