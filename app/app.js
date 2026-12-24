// Celia: shows the recipes from recipes.json (written by scripts/build_site.py).
const APP_VERSION = "dev"; // replaced by the build script
const REFRESH_AFTER_MS = 60_000;

const main = document.getElementById("main");
const state = {
  data: null, json: "", stale: false, loadedAt: 0,
  query: "", category: "", diets: new Set(), listScroll: 0,
};

const DIETS = ["vegetarian", "vegan", "lactose-free", "egg-free", "nut-free"];
const VEGAN_INCLUDES = ["vegetarian", "lactose-free", "egg-free"];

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

const formatDate = (iso) =>
  new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

/** localStorage that never throws (it can be blocked or full). */
const store = {
  get(key, fallback) {
    try {
      return JSON.parse(localStorage.getItem(key)) ?? fallback;
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {}
  },
};

const capitalize = (text) => text[0].toUpperCase() + text.slice(1);

const image = (recipe, props = {}) =>
  recipe.image && h("img", { src: `images/${encodeURIComponent(recipe.image)}`, alt: "", ...props });

// --- Data ----------------------------------------------------------------

/**
 * Reload to get new app code, at most once per version so it can never loop.
 * Returns false if there is nothing to do.
 */
function updateApp(version) {
  if (!version || version === APP_VERSION) return false;
  try {
    if (sessionStorage.getItem("celia-updated-to") === version) return false;
    sessionStorage.setItem("celia-updated-to", version);
    sessionStorage.setItem("celia-scroll", window.scrollY);
  } catch {
    return false;
  }
  location.reload();
  return true;
}

/** The position from before an update, so the reader doesn't lose their place. */
function takeSavedScroll() {
  try {
    const scroll = sessionStorage.getItem("celia-scroll");
    sessionStorage.removeItem("celia-scroll");
    return Number(scroll);
  } catch {
    return 0;
  }
}

async function load() {
  state.loadedAt = Date.now();
  try {
    const response = await fetch("recipes.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`recipes.json: ${response.status}`);
    const json = await response.text();
    const stale = response.headers.has("X-From-Cache"); // set by sw.js
    if (json === state.json && stale === state.stale) return;
    const data = JSON.parse(json);
    if (!stale && updateApp(data.app)) return;
    for (const recipe of data.recipes) {
      recipe.diets = new Set(recipe.diet);
      if (recipe.diets.has("vegan")) VEGAN_INCLUDES.forEach((diet) => recipe.diets.add(diet));
      recipe.titleIndex = normalize(recipe.title);
      recipe.searchIndex = normalize(
        [
          recipe.title,
          recipe.description,
          data.categories[recipe.category],
          ...(recipe.tags ?? []),
          ...recipe.diets,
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
  const savedScroll = takeSavedScroll();
  if (savedScroll) window.scrollTo(0, savedScroll);
}

function search() {
  const words = normalize(state.query).split(/\s+/).filter(Boolean);
  const inTitle = (r) => words.every((word) => r.titleIndex.includes(word));
  const found = state.data.recipes.filter(
    (r) =>
      (!state.category || r.category === state.category) &&
      [...state.diets].every((diet) => r.diets.has(diet)) &&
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

  const diets = DIETS.filter((diet) => state.data.recipes.some((r) => r.diets.has(diet)));
  state.diets = new Set(diets.filter((diet) => state.diets.has(diet)));

  const chip = (name, onclick) =>
    h("button", { type: "button", className: "chip", onclick: () => { onclick(); update(); } }, name);
  const categoryChips = categories.map(([slug, name]) => chip(name, () => { state.category = slug; }));
  const dietChips = diets.map((diet) =>
    chip(capitalize(diet), () => state.diets.delete(diet) || state.diets.add(diet)));
  const filter = (name, chips) =>
    h("div", { className: "filter", role: "group", "aria-label": name },
      h("span", { className: "filter-name" }, name), chips);

  function update() {
    categoryChips.forEach((el, i) => el.setAttribute("aria-pressed", categories[i][0] === state.category));
    dietChips.forEach((el, i) => el.setAttribute("aria-pressed", state.diets.has(diets[i])));
    const found = search();
    results.replaceChildren(...found.map(card));
    count.textContent = found.length
      ? `${found.length} ${found.length === 1 ? "recipe" : "recipes"}`
      : "No recipes found. Try a different word or filter.";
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
    filter("Category", categoryChips),
    diets.length > 0 && filter("Diet", dietChips),
    count,
    results,
  ];
}

// --- Recipe page ---------------------------------------------------------

// Ticks are saved by ingredient text, so they survive a reload, and a changed
// ingredient starts unticked again.
const TICKS = "celia-ticks";
const tickKey = (item) => [item.group, item.amount, item.unit, item.name].join("|");

function saveTicks(slug, ticks) {
  const all = store.get(TICKS, {});
  if (ticks.size) all[slug] = [...ticks];
  else delete all[slug];
  store.set(TICKS, all);
}

function ingredientPanel(recipe) {
  const ticks = new Set(store.get(TICKS, {})[recipe.slug]);
  const boxes = [];
  const clear = h("button", {
    type: "button",
    className: "clear",
    onclick: () => {
      boxes.forEach((box) => { box.checked = false; });
      ticks.clear();
      changed();
      boxes[0].focus();
    },
  }, "Clear all");
  function changed() {
    saveTicks(recipe.slug, ticks);
    clear.hidden = !boxes.some((box) => box.checked);
  }
  const published = new Set(state.data.recipes.map((r) => r.slug));
  const nodes = [];
  let group;
  let list;

  recipe.ingredients.forEach((item) => {
    if (!list || item.group !== group) {
      group = item.group;
      list = h("ul", { className: "ingredients" });
      nodes.push(group ? h("h3", {}, group) : "", list);
    }
    const amount = [item.amount?.replace("-", "–"), item.unit].filter(Boolean).join(" ");
    const link = item.links?.find((slug) => published.has(slug));
    const key = tickKey(item);
    const box = h("input", {
      type: "checkbox",
      checked: ticks.has(key),
      onchange: () => {
        if (box.checked) ticks.add(key);
        else ticks.delete(key);
        changed();
      },
    });
    boxes.push(box);
    list.append(
      h("li", {},
        h("label", {},
          box,
          h("span", {},
            amount && h("strong", {}, amount), amount && " ",
            link ? h("a", { href: `#/recipe/${link}` }, item.name) : item.name,
            item.note && h("span", { className: "note" }, `, ${item.note}`)),
        ),
      ),
    );
  });
  clear.hidden = !boxes.some((box) => box.checked);
  return h("section", { className: "panel" },
    h("div", { className: "panel-head" }, h("h2", {}, "Ingredients"), clear), nodes);
}

// Keep the screen on while a recipe is open, if the reader wants that.
const AWAKE = "celia-awake";
let wakeLock = null;
let wakeLockPending = false;

const wantsAwake = () => store.get(AWAKE, false) && Boolean(currentSlug()) && !document.hidden;

/** Request or release the lock. Returns false if the device refused it. */
async function updateWakeLock() {
  if (!("wakeLock" in navigator) || wakeLockPending) return true;
  if (!wantsAwake()) {
    wakeLock?.release();
    wakeLock = null;
    return true;
  }
  if (wakeLock && !wakeLock.released) return true;
  wakeLockPending = true;
  try {
    wakeLock = await navigator.wakeLock.request("screen");
  } catch {
    return false;
  } finally {
    wakeLockPending = false;
  }
  return wantsAwake() || updateWakeLock(); // the page may have changed meanwhile
}

function toolbar(recipe) {
  const message = h("p", { className: "message", role: "status" });

  const awake = "wakeLock" in navigator && h("button", {
    type: "button",
    className: "chip",
    "aria-pressed": store.get(AWAKE, false),
    onclick: async () => {
      const on = !store.get(AWAKE, false);
      store.set(AWAKE, on);
      awake.setAttribute("aria-pressed", on);
      message.textContent = on ? "The screen stays on while a recipe is open." : "";
      if (!(await updateWakeLock())) {
        store.set(AWAKE, false);
        awake.setAttribute("aria-pressed", false);
        message.textContent = "Your device did not allow this. Battery saver may be on.";
      }
    },
  }, "Keep screen on");

  const share = h("button", {
    type: "button",
    className: "chip",
    onclick: async () => {
      const url = `${location.origin}${location.pathname}#/recipe/${recipe.slug}`;
      try {
        if (navigator.share) {
          await navigator.share({ title: recipe.title, url });
        } else {
          await navigator.clipboard.writeText(url);
          message.textContent = "Link copied.";
        }
      } catch (error) {
        if (error.name !== "AbortError") message.textContent = `Copy this link: ${url}`;
      }
    },
  }, "Share");

  return h("div", { className: "toolbar" }, awake || "", share, message);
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
      toolbar(recipe),
      image(recipe, { className: "photo" }),
      h("dl", { className: "facts" }, facts.map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value)))),
      h("div", { className: "columns" },
        ingredientPanel(recipe),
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
        [SOURCES[recipe.source], recipe.source_detail, `Updated ${formatDate(recipe.updated)}`].filter(Boolean).join(" · ")),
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
  const version = h("p", { className: "version" }, `App version ${APP_VERSION}`);
  main.replaceChildren(...[notice, page, version].flat().filter(Boolean));
  document.title = recipe ? `${recipe.title} – Celia` : "Celia – Gluten-free cookbook";
  window.scrollTo(0, keepScroll ? scroll : slug ? 0 : state.listScroll);
  updateWakeLock();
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
  updateWakeLock(); // the browser drops the lock whenever the app is hidden
  if (!document.hidden && Date.now() - state.loadedAt > REFRESH_AFTER_MS) load();
});

load();
navigator.serviceWorker?.register("sw.js").catch(console.error);
