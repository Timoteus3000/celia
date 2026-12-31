// Celia: shows the recipes from recipes.json (written by scripts/build_site.py).
import de from "./lang/de.js";

const APP_VERSION = "dev"; // replaced by the build script
const REFRESH_AFTER_MS = 60_000;

const main = document.getElementById("main");
const state = {
  data: null, raw: null, json: "", stale: false, loadedAt: 0,
  query: "", category: "", diets: new Set(), showUnchecked: false, listScroll: 0,
};

const DIETS = ["vegetarian", "vegan", "lactose-free", "egg-free", "nut-free"];
const VEGAN_INCLUDES = ["vegetarian", "lactose-free", "egg-free"];

// --- Language ------------------------------------------------------------

/** English is the original. To add a language: a file in lang/, a line here and in sw.js. */
const LANGUAGES = {
  en: { name: "English", locale: "en-GB", decimal: ".", texts: {} },
  de: { name: "Deutsch", locale: "de-DE", decimal: ",", texts: de },
};
const LANGUAGE = "celia-language"; // only saved once the reader has chosen

/** The reader's choice, otherwise the language of the device, otherwise English. */
function pickLanguage() {
  const device = navigator.language?.toLowerCase().split("-")[0];
  return [store.get(LANGUAGE, null), device].find((code) => Object.hasOwn(LANGUAGES, code)) ?? "en";
}

/** Translate a text of the app and fill in {name}. */
const translate = (code, text, values = {}) =>
  (LANGUAGES[code].texts[text] ?? text).replace(/\{(\w+)\}/g, (_, key) => values[key]);
const t = (text, values) => translate(language, text, values);

/** "1.5" as it is written in this language. */
const localNumber = (text) => text.replaceAll(".", LANGUAGES[language].decimal);

/** Show the page in a language: also the texts that are in index.html. */
function applyLanguage(code) {
  language = code;
  document.documentElement.lang = code;
  for (const el of document.querySelectorAll("[data-t]")) {
    el.dataset.t ||= el.textContent;
    el.textContent = t(el.dataset.t);
  }
  const codes = Object.keys(LANGUAGES);
  const next = codes[(codes.indexOf(code) + 1) % codes.length];
  const button = document.getElementById("language");
  button.textContent = LANGUAGES[next].name;
  button.lang = next;
  button.onclick = () => {
    store.set(LANGUAGE, next);
    applyLanguage(next);
  };
  if (state.raw) state.data = prepare(state.raw);
  if (main.querySelector("h1")) render({ keepScroll: true }); // not while the recipes are loading
}

// --- Helpers -------------------------------------------------------------

/** Create an element. Text is never parsed as HTML. */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key in el) el[key] = value;
    else el.setAttribute(key, value);
  }
  el.append(...children.flat().filter((child) => child != null && child !== "" && child !== false));
  return el;
}

/** The name of a recipe version, e.g. "Crepes – Lactose-free". */
const fullTitle = (r) => (r.version ? `${r.title} – ${r.version}` : r.title);

/** Lowercase and drop accents, so "crepe" finds "crêpe". */
const normalize = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replaceAll("ß", "ss");

/** Turn **bold** into <strong> and, with a calculator, {500} into an amount that adjusts. */
const inline = (text, calc) =>
  text.split(/\*\*(.+?)\*\*/).flatMap((part, i) => {
    const content = calc ? calc.fill(part) : [part];
    return i % 2 ? h("strong", {}, content) : content;
  });

const totalTime = (r) => (r.prep_time ?? 0) + (r.cook_time ?? 0) + (r.rest_time ?? 0);

function duration(minutes) {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return [hours && `${hours} h`, rest && `${rest} min`].filter(Boolean).join(" ");
}

const formatDate = (iso) =>
  new Date(iso).toLocaleDateString(LANGUAGES[language].locale, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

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

let language = pickLanguage();

const capitalize = (text) => text[0].toUpperCase() + text.slice(1);

/** A photo that can't be loaded (e.g. offline) disappears instead of leaving a gap. */
const photo = (src, props) => h("img", { ...props, src, onerror: (event) => event.target.remove() });

/** The cover, as a small preview made by the build script. */
const preview = ({ images: [cover] = [] }) =>
  cover && photo(`images/small/${encodeURIComponent(cover)}`, { alt: "", loading: "lazy" });

/** All photos. Several of them scroll sideways. */
function gallery({ title, images = [] }) {
  if (!images.length) return null;
  const photos = images.map((name, i) =>
    photo(`images/${encodeURIComponent(name)}`, {
      alt: images.length > 1 ? t("{title}, photo {n} of {total}", { title, n: i + 1, total: images.length }) : title,
      loading: i ? "lazy" : "eager",
    }));
  return photos.length > 1
    ? h("div", { className: "photos several", role: "group", "aria-label": t("Photos"), tabIndex: 0 }, photos)
    : h("div", { className: "photos" }, photos);
}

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

/**
 * A version is a full recipe of its own, with its own diets, ingredients and steps.
 * It is only as well checked as the original it is based on.
 */
const makeVersion = (recipe, { id, name, notes, ...changes }) => ({
  ...recipe,
  ...changes,
  version: name,
  versionNotes: notes,
  path: `${recipe.slug}/${id}`,
  unchecked: Boolean(recipe.unchecked || changes.unchecked),
  untested: Boolean(recipe.untested || changes.untested),
  gluten_pending: Boolean(recipe.gluten_pending || changes.gluten_pending),
});

/**
 * Put translated texts over a recipe or version. Amounts, diets and checks always come
 * from the original, and texts without a translation stay in English.
 */
const localize = (item, texts = {}) => ({
  ...item,
  ...texts,
  ingredients: item.ingredients.map((ingredient, i) =>
    ({ ...ingredient, ...texts.ingredients?.[i], tick: tickKey(ingredient), english: ingredient.name })),
});

/** All recipes with their versions in one language. Everything unchecked is marked. */
function localizedRecipes(data, code) {
  const mark = (list) => (list ?? []).map((item) => ({ ...item, unchecked: true }));
  return [...data.recipes, ...mark(data.unchecked)].map((original) => {
    const { versions = {}, checked, missing, ...texts } = original.translations?.[code] ?? {};
    const recipe = localize(original, texts);
    recipe.path = recipe.slug;
    recipe.translation = { exists: Boolean(original.translations?.[code]), checked, missing };
    const variants = [...(original.variants ?? []), ...mark(original.unchecked_variants)];
    recipe.versions = [recipe, ...variants.map((variant) => makeVersion(recipe, localize(variant, versions[variant.id])))];
    for (const version of recipe.versions) version.versions = recipe.versions;
    return recipe;
  });
}

/** The data for the current language. The search finds the words of all languages. */
function prepare(data) {
  const all = Object.keys(LANGUAGES).map((code) => [code, localizedRecipes(data, code)]);
  const recipes = all.find(([code]) => code === language)[1];
  recipes.forEach((recipe, i) => recipe.versions.forEach((version, j) =>
    addIndex(version, all.map(([code, list]) => [code, list[i].versions[j]]), data.categories)));
  recipes.sort((a, b) => a.title.localeCompare(b.title, language));
  return { ...data, recipes };
}

const isVisible = (version) => state.showUnchecked || !version.unchecked;

function addIndex(version, translations, categories) {
  version.diets = new Set(version.diet);
  if (version.diets.has("vegan")) VEGAN_INCLUDES.forEach((diet) => version.diets.add(diet));
  version.titleIndex = normalize(translations.map(([, r]) => r.title).join(" "));
  version.searchIndex = normalize(
    [
      ...(version.tags ?? []),
      ...version.diets,
      ...translations.flatMap(([code, r]) => [
        r.title,
        r.description,
        translate(code, categories[version.category]),
        ...[...version.diets].map((diet) => translate(code, capitalize(diet))),
        ...r.ingredients.map((i) => i.name),
      ]),
    ].join(" "),
  );
}

async function load() {
  state.loadedAt = Date.now();
  try {
    const response = await fetch("recipes.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`recipes.json: ${response.status}`);
    const json = await response.text();
    const stale = response.headers.has("X-From-Cache"); // set by sw.js
    if (json === state.json && stale === state.stale) return;
    const raw = JSON.parse(json);
    if (!stale && updateApp(raw.app)) return;
    Object.assign(state, { raw, data: prepare(raw), json, stale });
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
  const matches = (r) =>
    (!state.category || r.category === state.category) &&
    [...state.diets].every((diet) => r.diets.has(diet)) &&
    words.every((word) => r.searchIndex.includes(word));
  // One card per recipe: the original if it fits, otherwise the first version that fits
  // completely. Two versions that each fit only half never count. Checked versions go first.
  const found = state.data.recipes
    .map(({ versions }) =>
      versions.find((r) => !r.unchecked && matches(r)) ?? versions.find((r) => isVisible(r) && matches(r)))
    .filter(Boolean);
  return words.length ? [...found.filter(inTitle), ...found.filter((r) => !inTitle(r))] : found;
}

// --- Start page ----------------------------------------------------------

const warningBadges = (recipe) => [
  recipe.gluten_pending && h("span", { className: "badge warn" }, t("Gluten not checked")),
  recipe.untested && h("span", { className: "badge warn" }, t("Untested")),
].filter(Boolean);

function card(recipe) {
  const time = totalTime(recipe);
  return h("li", {},
    h("a", { className: "card", href: `#/recipe/${recipe.path}` },
      preview(recipe),
      h("div", { className: "card-text" },
        h("span", { className: "category" }, t(state.data.categories[recipe.category])),
        h("h2", {}, recipe.title),
        h("span", { className: "badges" },
          recipe.version && h("span", { className: "badge" }, t("{name} version", { name: recipe.version })),
          warningBadges(recipe)),
        recipe.description && h("p", {}, recipe.description),
        h("span", { className: "meta" },
          [time && duration(time), recipe.difficulty && t(capitalize(recipe.difficulty))].filter(Boolean).join(" · ")),
      ),
    ),
  );
}

function listPage() {
  const results = h("ul", { className: "cards" });
  const count = h("p", { className: "count", role: "status" });
  const versions = state.data.recipes.flatMap((r) => r.versions);
  const visible = versions.filter(isVisible);
  const used = new Set(visible.map((r) => r.category));
  const categories = [["", t("All")],
    ...Object.entries(state.data.categories).filter(([slug]) => used.has(slug)).map(([slug, name]) => [slug, t(name)])];
  if (!used.has(state.category)) state.category = "";

  const diets = DIETS.filter((diet) => visible.some((r) => r.diets.has(diet)));
  state.diets = new Set(diets.filter((diet) => state.diets.has(diet)));

  const chip = (name, onclick) =>
    h("button", { type: "button", className: "chip", onclick: () => { onclick(); update(); } }, name);
  const categoryChips = categories.map(([slug, name]) => chip(name, () => { state.category = slug; }));
  const dietChips = diets.map((diet) =>
    chip(t(capitalize(diet)), () => state.diets.delete(diet) || state.diets.add(diet)));
  const untested = h("button", {
    type: "button",
    className: "chip untested",
    "aria-pressed": state.showUnchecked,
    onclick: () => {
      state.showUnchecked = !state.showUnchecked;
      render({ keepScroll: true }); // the other filters can change too
      main.querySelector(".untested").focus({ preventScroll: true });
    },
  }, t("Show untested"));
  const filter = (name, chips) =>
    h("div", { className: "filter", role: "group", "aria-label": name },
      h("span", { className: "filter-name" }, name), chips);

  function update() {
    categoryChips.forEach((el, i) => el.setAttribute("aria-pressed", categories[i][0] === state.category));
    dietChips.forEach((el, i) => el.setAttribute("aria-pressed", state.diets.has(diets[i])));
    const found = search();
    results.replaceChildren(...found.map(card));
    count.textContent = found.length
      ? t(found.length === 1 ? "{n} recipe" : "{n} recipes", { n: found.length })
      : t("No recipes found. Try a different word or filter.");
  }
  update();

  return [
    h("h1", { tabIndex: -1 }, t("Gluten-free recipes")),
    h("input", {
      type: "search",
      className: "search",
      placeholder: t("Search recipes or ingredients"),
      "aria-label": t("Search recipes or ingredients"),
      autocomplete: "off",
      value: state.query,
      oninput: (event) => {
        state.query = event.target.value;
        update();
      },
    }),
    filter(t("Category"), categoryChips),
    diets.length > 0 && filter(t("Diet"), dietChips),
    versions.some((r) => r.unchecked) && filter(t("Status"), untested),
    count,
    results,
  ];
}

// --- Amounts -------------------------------------------------------------

const FACTORS = "celia-amounts"; // saved by recipe, so all its versions use the same
const ROUND = "celia-round";
const FRACTIONS = { "½": 1 / 2, "¼": 1 / 4, "¾": 3 / 4, "⅓": 1 / 3, "⅔": 2 / 3 };

/** "1.5", "½" or "1/2" is one number, "2-3" is two. */
const parseAmount = (text) => text.split("-").map((part) => {
  const [top, bottom = 1] = part.split("/");
  return FRACTIONS[part] ?? top / bottom;
});

const exact = (value) => String(Number(value.toFixed(value < 0.1 ? 3 : 2)));

/** To a value that is easy to measure, but never to 0. */
function rounded(value, unit) {
  let step = value < 1 ? 0.25 : 0.5; // spoons, eggs, cans ...
  if (unit === "g" || unit === "ml") step = value < 10 ? 0.5 : value < 100 ? 1 : value < 1000 ? 5 : 10;
  if (unit === "kg" || unit === "l") step = 0.05;
  return exact(Math.max(step, Math.round(value / step) * step));
}

/** What someone typed, or null. Accepts "1,5", and "1.900" or "1,900" for whole grams. */
function parseInput(text, unit) {
  let number = text.trim();
  if ((unit === "g" || unit === "ml") && /^[1-9]\d{0,2}([.,]\d{3})+$/.test(number)) number = number.replace(/[.,]/g, "");
  number = number.replace(",", ".");
  return /^\d*\.?\d+$/.test(number) && Number(number) > 0 ? Number(number) : null;
}

/** Keeps every amount on a recipe page in step with the chosen portions. */
function makeCalculator(recipe) {
  const saved = store.get(FACTORS, {})[recipe.slug];
  const listeners = [];
  const calc = {
    factor: saved > 0 && Number.isFinite(saved) ? saved : 1,
    round: store.get(ROUND, false) === true,
    onChange(listener) {
      listeners.push(listener);
      listener();
    },
    setFactor(factor) {
      // Back at the original (e.g. 4 of 4 portions), without rounding errors.
      calc.factor = Math.abs(factor - 1) < 1e-9 ? 1 : factor;
      const all = store.get(FACTORS, {});
      if (calc.factor === 1) delete all[recipe.slug];
      else all[recipe.slug] = calc.factor;
      store.set(FACTORS, all);
      listeners.forEach((listener) => listener());
    },
    setRound(round) {
      calc.round = round;
      store.set(ROUND, round);
      listeners.forEach((listener) => listener());
    },
    format(text, unit) {
      if (calc.factor === 1) return localNumber(text.replace("-", "–"));
      const values = parseAmount(text).map((value) =>
        (calc.round ? rounded(value * calc.factor, unit) : exact(value * calc.factor)));
      return localNumber([...new Set(values)].join("–"));
    },
    /** Always shows the current amount. Browsers must not translate it, or it could stop changing. */
    amount(text, unit) {
      const node = h("span", { translate: false });
      calc.onChange(() => { node.textContent = calc.format(text, unit); });
      return node;
    },
    /** Replace the marked amounts in "Add {500} ml water". */
    fill: (text) => text.split(/\{([^{}]+)\}/).map((part, i, parts) =>
      (i % 2 ? calc.amount(part, parts[i + 1].match(/^ ([a-z]+)/)?.[1]) : part)),
  };
  return calc;
}

/** Choose the portions, or how much of one ingredient there is. */
function amountPicker(recipe, calc) {
  const unit = recipe.servings_unit ?? t("servings");
  const portions = () => Number((calc.factor * recipe.servings).toFixed(6));

  /** A number field that follows the calculator, except while someone types in it. */
  function numberField(label, current, unitOf, apply) {
    const show = () => {
      field.value = localNumber(current());
      field.removeAttribute("aria-invalid");
    };
    const field = h("input", {
      type: "text",
      inputMode: "decimal",
      autocomplete: "off",
      "aria-label": label,
      oninput: () => {
        const value = parseInput(field.value, unitOf());
        if (value) apply(value);
        field.setAttribute("aria-invalid", !value);
      },
      onblur: show,
    });
    calc.onChange(() => { if (document.activeElement !== field) show(); });
    return { field, show };
  }

  const { field } = numberField(t("Number of {unit}", { unit }), () => exact(portions()), () => null,
    (value) => calc.setFactor(value / recipe.servings));
  const step = (name, label, next) => h("button", {
    type: "button", className: "chip", "aria-label": label, onclick: () => calc.setFactor(next() / recipe.servings),
  }, name);
  const less = step("−", t("Fewer {unit}", { unit }), () => Math.ceil(portions()) - 1);
  const more = step("+", t("More {unit}", { unit }), () => Math.floor(portions()) + 1);
  calc.onChange(() => { less.disabled = portions() <= 1; });

  // Ranges and "to taste" are too vague to calculate from.
  const usable = recipe.ingredients.filter((item) => item.amount && !item.amount.includes("-"));
  const twice = (item) => usable.filter((other) => other.name === item.name).length > 1;
  let have = "";
  if (usable.length) {
    const item = () => usable[select.selectedIndex];
    const base = () => parseAmount(item().amount)[0];
    const unitName = h("span", {});
    const select = h("select", { "aria-label": t("Ingredient") }, usable.map((entry) =>
      h("option", {}, twice(entry) && entry.group ? `${entry.name} (${entry.group})` : entry.name)));
    const amount = numberField(t("Amount you have"), () => exact(base() * calc.factor), () => item().unit,
      (value) => calc.setFactor(value / base()));
    const choose = () => {
      unitName.textContent = item().unit ? t(item().unit) : "";
      amount.show();
    };
    select.addEventListener("change", choose);
    choose();
    have = h("details", {},
      h("summary", {}, t("I have a different amount")),
      h("p", {}, t("Choose an ingredient and enter how much you have. For a mix, such as turkey and beef, enter the total.")),
      select, h("div", { className: "row" }, amount.field, unitName));
  }

  const round = h("button", { type: "button", className: "chip", onclick: () => calc.setRound(!calc.round) }, t("Round amounts"));
  const reset = h("button", {
    type: "button",
    className: "clear",
    onclick: () => {
      calc.setFactor(1);
      more.focus(); // this button is hidden now
    },
  }, t("Reset amounts"));
  const status = h("p", { className: "scaled", role: "status" });
  const hint = h("p", { className: "hint" },
    t("Times, temperatures and pan sizes stay the same, so check them yourself. The notes show the original amounts."),
    ["bread", "baking"].includes(recipe.category) && ` ${t("Baking is sensitive: better bake several batches than one very big one.")}`);
  const extra = h("div", { className: "row" }, round, reset);
  calc.onChange(() => {
    const changed = calc.factor !== 1;
    extra.hidden = hint.hidden = !changed;
    round.setAttribute("aria-pressed", calc.round);
    status.textContent = changed
      ? t("Calculated for {n} {unit} (original: {original})",
        { n: localNumber(exact(portions())), unit, original: localNumber(String(recipe.servings)) })
      : "";
  });

  return h("div", { className: "amounts" },
    h("div", { className: "row" }, less, field, more, h("span", {}, unit)), have, status, extra, hint);
}

// --- Recipe page ---------------------------------------------------------

// Ticks are saved by ingredient text, so they survive a reload, and a changed
// ingredient starts unticked again. Always the English text, so they also survive a new language.
const TICKS = "celia-ticks";
const tickKey = (item) => [item.group, item.amount, item.unit, item.name].join("|");

function saveTicks(path, ticks) {
  const all = store.get(TICKS, {});
  if (ticks.size) all[path] = [...ticks];
  else delete all[path];
  store.set(TICKS, all);
}

function ingredientPanel(recipe, calc) {
  const ticks = new Set(store.get(TICKS, {})[recipe.path]);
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
  }, t("Clear all"));
  function changed() {
    saveTicks(recipe.path, ticks);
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
    const link = item.links?.find((slug) => published.has(slug));
    const key = item.tick;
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
            item.amount && h("strong", {}, calc.amount(item.amount, item.unit), item.unit && ` ${t(item.unit)}`),
            item.amount && " ",
            link ? h("a", { href: `#/recipe/${link}` }, item.name) : item.name,
            item.note && h("span", { className: "note" }, ", ", calc.fill(item.note)),
            item.replaces && h("span", { className: "replaces" }, t("instead of {name}", { name: item.replaces }))),
        ),
      ),
    );
  });
  clear.hidden = !boxes.some((box) => box.checked);
  return h("section", { className: "panel" },
    h("div", { className: "panel-head" }, h("h2", {}, t("Ingredients")), clear), amountPicker(recipe, calc), nodes);
}

// Keep the screen on while a recipe is open, if the reader wants that.
const AWAKE = "celia-awake";
let wakeLock = null;
let wakeLockPending = false;

const wantsAwake = () => store.get(AWAKE, false) && Boolean(currentPath()) && !document.hidden;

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
      message.textContent = on ? t("The screen stays on while a recipe is open.") : "";
      if (!(await updateWakeLock())) {
        store.set(AWAKE, false);
        awake.setAttribute("aria-pressed", false);
        message.textContent = t("Your device did not allow this. Battery saver may be on.");
      }
    },
  }, t("Keep screen on"));

  const share = h("button", {
    type: "button",
    className: "chip",
    onclick: async () => {
      const url = `${location.origin}${location.pathname}#/recipe/${recipe.path}`;
      try {
        if (navigator.share) {
          await navigator.share({ title: fullTitle(recipe), url });
        } else {
          await navigator.clipboard.writeText(url);
          message.textContent = t("Link copied.");
        }
      } catch (error) {
        if (error.name !== "AbortError") message.textContent = t("Copy this link: {url}", { url });
      }
    },
  }, t("Share"));

  return h("div", { className: "toolbar" }, awake || "", share, message);
}

const SOURCES = {
  own: "Own recipe",
  ai: "Created with AI, then cooked and tested",
  web: "From the web",
  book: "From a book",
  family: "Family recipe",
};

/** Links to the original and all other versions of the recipe. */
function versionPicker(recipe) {
  const versions = recipe.versions.filter((version) => isVisible(version) || version === recipe || !version.version);
  if (versions.length < 2) return "";
  return h("nav", { className: "filter versions", "aria-label": t("Version") },
    h("span", { className: "filter-name" }, t("Version")),
    versions.map((version) => {
      const link = h("a", { className: "chip", href: `#/recipe/${version.path}` }, version.version ?? t("Original"));
      if (version.path === recipe.path) link.setAttribute("aria-current", "page");
      return link;
    }));
}

const noteList = (title, notes) => (notes?.length ? [
  h("h2", {}, title),
  h("ul", { className: "notes" }, notes.map((note) => h("li", {}, inline(note)))),
] : "");

const uncheckedWarning = (recipe) => recipe.unchecked && h("div", { className: "warning", role: "note" },
  recipe.gluten_pending && h("p", {}, h("strong", {}, t("Gluten not checked.")), " ",
    t("Nobody has confirmed yet that this recipe is gluten-free. Check every ingredient yourself before you cook it.")),
  recipe.untested && h("p", {}, h("strong", {}, t("Untested.")), " ", t("Nobody has cooked this recipe yet.")));

/** Says so if a translation is missing, incomplete or not confirmed by the owner. */
function translationNote({ translation: { exists, checked, missing } }) {
  if (language === "en") return "";
  const text = !exists ? t("This recipe is not translated yet.") : [
    missing && t("Some texts are not translated yet and shown in English."),
    !checked && t("This translation has not been checked yet. If anything is unclear, the English original counts."),
  ].filter(Boolean).join(" ");
  return text && h("p", { className: "translation" }, text);
}

/** Advice that no ingredient check can give. */
const kitchenAdvice = (recipe) => h("div", { className: "kitchen" },
  h("p", {}, h("strong", {}, t("Use clean equipment.")), " ",
    t("Air fryers, toasters, colanders, grinders and wooden spoons can carry gluten from other food.")),
  recipe.ingredients.some((item) => /\boats?\b|\boatmeal\b/i.test(item.english)) &&
    h("p", {}, h("strong", {}, t("Contains oats.")), " ",
      t("Some people with celiac disease react even to certified gluten-free oats. Ask your guests first.")));

function recipePage(recipe) {
  const calc = makeCalculator(recipe);
  const facts = [
    [t("Makes"), [calc.amount(String(recipe.servings)), ` ${recipe.servings_unit ?? t("servings")}`]],
    [t("Prep"), duration(recipe.prep_time ?? 0)],
    [t("Cook"), duration(recipe.cook_time ?? 0)],
    [t("Rest"), duration(recipe.rest_time ?? 0)],
    [t("Difficulty"), recipe.difficulty && t(capitalize(recipe.difficulty))],
    [t("Diet"), (recipe.diet ?? []).map((diet) => t(capitalize(diet))).join(", ")],
  ].filter(([, value]) => value);

  return [
    h("a", { className: "back", href: "#/" }, t("← All recipes")),
    h("article", {},
      h("span", { className: "category" }, t(state.data.categories[recipe.category])),
      h("h1", { tabIndex: -1 }, fullTitle(recipe)),
      uncheckedWarning(recipe),
      translationNote(recipe),
      recipe.description && h("p", { className: "lead" }, recipe.description),
      versionPicker(recipe),
      toolbar(recipe),
      gallery(recipe),
      h("dl", { className: "facts" }, facts.map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value)))),
      h("div", { className: "columns" },
        ingredientPanel(recipe, calc),
        h("section", {},
          h("h2", {}, t("Instructions")),
          kitchenAdvice(recipe),
          h("ol", { className: "steps" },
            recipe.steps.map((step) => h("li", {}, h("h3", {}, calc.fill(step.title)), h("p", {}, inline(step.text, calc))))),
          noteList(t("Notes on the {name} version", { name: recipe.version }), recipe.versionNotes),
          noteList(t(recipe.version ? "Notes on the original recipe" : "Notes"), recipe.notes)),
      ),
      h("p", { className: "source" },
        [
          t(recipe.source === "ai" && recipe.untested ? "Created with AI" : SOURCES[recipe.source]),
          recipe.source_detail,
          t("Updated {date}", { date: formatDate(recipe.updated) }),
        ].filter(Boolean).join(" · ")),
    ),
  ];
}

// --- Pages ---------------------------------------------------------------

function messagePage(title, text, action) {
  return [h("h1", { tabIndex: -1 }, title), h("p", {}, text), action];
}

/** "crepes" or, for a version, "crepes/lactose-free". */
const currentPath = () => location.hash.match(/^#\/recipe\/([a-z0-9-]+(?:\/[a-z0-9-]+)?)$/)?.[1];

function render({ keepScroll = false } = {}) {
  const scroll = window.scrollY;
  const path = currentPath();
  const original = state.data?.recipes.find((r) => r.slug === path?.split("/")[0]);
  const recipe = original?.versions.find((r) => r.path === path);
  let page;

  if (!state.data) {
    page = messagePage(t("Recipes could not be loaded"), t("Check your internet connection and try again."),
      h("button", { type: "button", className: "chip", onclick: load }, t("Try again")));
  } else if (!path) {
    page = listPage();
  } else if (recipe) {
    page = recipePage(recipe);
  } else if (original) {
    // Never show the original instead: it may contain what the reader avoids.
    page = messagePage(t("Version not found"), t("This version is not in the cookbook anymore."),
      h("a", { href: `#/recipe/${original.path}` }, t("Show the original recipe: {title}", { title: original.title })));
  } else {
    page = messagePage(t("Recipe not found"), t("It may have been removed from the cookbook."),
      h("a", { href: "#/" }, t("Show all recipes")));
  }

  const notice = state.data && state.stale &&
    h("p", { className: "stale", role: "status" },
      t("The latest recipes could not be loaded. You are seeing the copy saved on this device."));
  const version = h("p", { className: "version" }, t("App version {version}", { version: APP_VERSION }));
  main.replaceChildren(...[notice, page, version].flat().filter(Boolean));
  document.title = recipe ? `${fullTitle(recipe)} – Celia` : `Celia – ${t("Gluten-free cookbook")}`;
  window.scrollTo(0, keepScroll ? scroll : path ? 0 : state.listScroll);
  updateWakeLock();
}

// Remember where the list was, so "back" returns to the same place.
history.scrollRestoration = "manual";
let onList = !currentPath();
window.addEventListener("scroll", () => {
  if (onList && !currentPath()) state.listScroll = window.scrollY;
}, { passive: true });

window.addEventListener("hashchange", () => {
  onList = false;
  render();
  onList = !currentPath();
  main.querySelector("h1")?.focus({ preventScroll: true });
});

// An installed app can stay open for days: look for changes when it is used again.
document.addEventListener("visibilitychange", () => {
  updateWakeLock(); // the browser drops the lock whenever the app is hidden
  if (!document.hidden && Date.now() - state.loadedAt > REFRESH_AFTER_MS) load();
});

window.addEventListener("languagechange", () => applyLanguage(pickLanguage()));

applyLanguage(language);
load();
navigator.serviceWorker?.register("sw.js").catch(console.error);
