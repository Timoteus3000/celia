"""Tests for the website in a real browser. Run: python -m pytest scripts

Uses the browser that is already installed: Edge on Windows, Chrome elsewhere.
Most tests use the made-up recipes below, so editing the cookbook can't break them.
"""
import json
import re
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from build_site import APP_DIR, build
from validate import CATEGORIES, ROOT, UNITS


def recipe(slug, title, category, diet, ingredients, **extra):
    return {
        "slug": slug, "title": title, "category": category, "diet": diet, "ingredients": ingredients,
        "servings": 4, "prep_time": 70, "source": "own", "updated": "2026-12-04",
        "steps": [{"title": "Mix", "text": "Mix **well**."}], "notes": ["<b>Not HTML</b>"], **extra,
    }


def version(id, name, diet, ingredient, replaces):
    return {
        "id": id, "name": name, "diet": diet, "notes": [f"About {ingredient}."],
        "ingredients": [{"name": ingredient, "replaces": replaces}],
        "steps": [{"title": f"Mix the {ingredient}", "text": "Mix."}],
    }


GERMAN = {
    "de": {
        "title": "Gulasch", "servings_unit": "Portionen", "missing": 0, "checked": False,
        "ingredients": [
            {"name": "Rindfleisch", "note": "etwa {1.5} Packungen"}, {"name": "Wasser"}, {"name": "Paprikapulver"},
            {"name": "Zwiebeln"}, {"name": "Salz", "note": "nach Geschmack"}],
        "steps": [{"title": "Kochen", "text": "**{600} g Rindfleisch** und {½} TL Salz 10 Minuten kochen."}],
        "notes": ["Schmeckt am nächsten Tag besser."],
        "versions": {"vegan": {
            "name": "Vegan", "ingredients": [{"name": "Räuchertofu", "replaces": "Rindfleisch"}],
            "steps": [{"title": "Tofu braten", "text": "Braten."}], "notes": ["Mit Tofu."]}},
    },
}

DATA = {
    "categories": {"main": "Main Dishes", "dessert": "Desserts", "soup": "Soups"},
    "recipes": [
        recipe("crepes", "Crêpes", "dessert", ["vegetarian"], [
            {"amount": "2-3", "name": "eggs", "note": "size L"}, {"amount": "30", "unit": "g", "name": "butter"}],
            images=["crepes.jpg", "crepes-2.jpg", "missing.jpg"],
            variants=[
                version("egg-free", "Egg-free", ["vegetarian", "egg-free"], "Egg powder", "eggs"),
                version("lactose-free", "Lactose-free", ["vegetarian", "lactose-free"], "Margarine", "butter"),
            ],
            unchecked_variants=[
                {**version("nut-free", "Nut-free", ["nut-free"], "Seeds", "butter"), "untested": False, "gluten_pending": True},
            ]),
        recipe("curry", "Curry", "main", ["vegan"], [{"amount": "1", "unit": "can", "name": "chickpeas"}, {"name": "rolled oats"}], images=["curry.jpg"]),
        recipe("steak", "Steak", "main", ["lactose-free"], [{"amount": "2", "name": "steaks"}]),
    ],
    "unchecked": [
        recipe("goulash", "Goulash", "soup", ["egg-free"], [
            {"amount": "600", "unit": "g", "name": "beef", "note": "about {1.5} packs"},
            {"amount": "50-100", "unit": "ml", "name": "water"},
            {"amount": "1", "unit": "tsp", "name": "paprika"},
            {"amount": "3", "name": "onions"},
            {"name": "Salt", "note": "to taste"}],
            steps=[{"title": "Boil", "text": "Add **{600} g beef** and {½} tsp salt, cook for 10 minutes."}],
            variants=[version("vegan", "Vegan", ["vegan"], "Tofu", "beef")], source="ai",
            untested=True, gluten_pending=True, translations=GERMAN),
    ],
}


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(folder):
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge" if sys.platform == "win32" else "chrome")
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    folder = tmp_path_factory.mktemp("site") / "dist"
    DATA["app"] = build(folder)["app"]
    (folder / "recipes.json").write_text(json.dumps(DATA), encoding="utf-8")
    for name in ("crepes.jpg", "crepes-2.jpg", "curry.jpg"):
        for target in (folder / "images", folder / "images" / "small"):
            Image.new("RGB", (400, 600), "orange").save(target / name)
    server, url = serve(folder)
    yield url
    server.shutdown()


@pytest.fixture
def open_page(browser):
    """Open pages in a fresh profile and fail the test on any JavaScript error."""
    contexts, errors = [], []

    def open_page(url, **options):
        context = browser.new_context(**{"service_workers": "block", "locale": "en-US", **options})
        context.set_default_timeout(5000)
        contexts.append(context)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        page.wait_for_selector("h1")
        return page

    yield open_page
    for context in contexts:
        context.close()
    assert errors == []


def titles(page):
    return page.locator(".card h2").all_inner_texts()


def wait_until(page, script):
    """Like page.wait_for_function, which the site's security policy blocks."""
    for _ in range(100):
        if page.evaluate(f"Boolean({script})"):
            return
        page.wait_for_timeout(50)
    pytest.fail(f"never became true: {script}")


def test_search(open_page, site):
    page = open_page(site)
    search = page.get_by_role("searchbox")
    for query, found in [("CREPE", ["Crêpes"]), ("chickpeas", ["Curry"]), ("main", ["Curry", "Steak"]), ("xyz", [])]:
        search.fill(query)
        assert titles(page) == found
    expect(page.get_by_text("No recipes found")).to_be_visible()


def test_filters(open_page, site):
    page = open_page(site)
    expect(page.get_by_role("button", name="Soups")).to_have_count(0)
    page.get_by_role("button", name="Lactose-free").click()
    assert titles(page) == ["Crêpes", "Curry", "Steak"]  # vegan includes lactose-free
    expect(page.locator(".badge")).to_have_text(["Lactose-free version"])
    page.get_by_role("button", name="Egg-free").click()
    assert titles(page) == ["Curry"]  # no crêpes version is both
    page.get_by_role("button", name="Desserts").click()
    assert titles(page) == []
    page.get_by_role("button", name="All").click()
    page.get_by_role("button", name="Lactose-free").click()
    page.get_by_role("button", name="Egg-free").click()
    page.get_by_role("button", name="Vegetarian").click()
    assert titles(page) == ["Crêpes", "Curry"]
    expect(page.locator(".badge")).to_have_count(0)  # the original fits


def test_untested_recipes_only_show_on_request(open_page, site):
    page = open_page(site)
    toggle = page.get_by_role("button", name="Show untested")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    expect(page.locator(".badge.warn")).to_have_count(0)
    page.get_by_role("searchbox").fill("goulash")
    assert titles(page) == []
    page.get_by_role("searchbox").fill("")
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle).to_be_focused()
    assert titles(page) == ["Crêpes", "Curry", "Goulash", "Steak"]
    expect(page.locator(".badge.warn")).to_have_text(["Gluten not checked", "Untested"])
    page.get_by_role("button", name="Nut-free").click()  # only an unchecked version fits
    expect(page.locator(".badge")).to_have_text(["Nut-free version", "Gluten not checked"])
    toggle.click()
    assert titles(page) == ["Crêpes", "Curry", "Steak"]  # the diet nobody else has is gone again
    page.reload()
    expect(toggle).to_have_attribute("aria-pressed", "false")


def test_unchecked_recipe_warns(open_page, site):
    page = open_page(f"{site}#/recipe/crepes")
    warning = page.get_by_role("note")
    expect(warning).to_have_count(0)
    picker = page.get_by_role("navigation", name="Version").get_by_role("link")
    expect(picker).to_have_text(["Original", "Egg-free", "Lactose-free"])
    page.goto(f"{site}#/recipe/crepes/nut-free")  # e.g. from a shared link
    expect(warning).to_contain_text("Gluten not checked.")
    expect(warning).not_to_contain_text("Untested")
    page.goto(f"{site}#/recipe/goulash")
    expect(warning).to_contain_text("Untested.")
    expect(page.locator(".source")).not_to_contain_text("tested")
    page.goto(f"{site}#/recipe/goulash/vegan")  # as unchecked as its original
    expect(warning).to_contain_text("Gluten not checked.")
    page.emulate_media(media="print")
    expect(warning).to_be_visible()


def ingredients(page):
    return page.locator(".ingredients li").all_inner_texts()


def test_kitchen_advice(open_page, site):
    page = open_page(f"{site}#/recipe/crepes")
    advice = page.locator(".kitchen")
    expect(advice).to_contain_text("Use clean equipment.")
    expect(advice).not_to_contain_text("oats")
    page.goto(f"{site}#/recipe/curry")
    expect(advice).to_contain_text("Contains oats.")
    page.emulate_media(media="print")
    expect(advice).to_be_visible()


def test_portions(open_page, site):
    page = open_page(f"{site}#/recipe/goulash")
    original = ["600 g beef, about 1.5 packs", "50–100 ml water", "1 tsp paprika", "3 onions", "Salt, to taste"]
    assert ingredients(page) == original
    expect(page.locator(".steps p")).to_have_text("Add 600 g beef and ½ tsp salt, cook for 10 minutes.")
    page.get_by_role("button", name="More servings").click()
    portions = page.get_by_label("Number of servings")
    expect(portions).to_have_value("5")
    assert ingredients(page) == [
        "750 g beef, about 1.88 packs", "62.5–125 ml water", "1.25 tsp paprika", "3.75 onions", "Salt, to taste"]
    expect(page.locator(".steps p")).to_have_text("Add 750 g beef and 0.63 tsp salt, cook for 10 minutes.")
    expect(page.locator(".steps strong")).to_have_text("750 g beef")
    expect(page.locator(".facts dd").first).to_have_text("5 servings")
    portions.fill("1")
    expect(page.get_by_role("button", name="Fewer servings")).to_be_disabled()
    for wrong in ("", "0", "-2", "abc"):  # keeps the last amount
        portions.fill(wrong)
        expect(portions).to_have_attribute("aria-invalid", "true")
        assert ingredients(page)[0] == "150 g beef, about 0.38 packs"
    portions.blur()
    expect(portions).to_have_value("1")
    page.get_by_role("button", name="Reset amounts").click()
    assert ingredients(page) == original
    expect(page.get_by_text("Calculated for")).to_have_count(0)


def test_amount_you_have(open_page, site):
    page = open_page(f"{site}#/recipe/goulash")
    page.get_by_text("I have a different amount").click()
    select, have = page.get_by_label("Ingredient", exact=True), page.get_by_label("Amount you have")
    assert select.locator("option").all_inner_texts() == ["beef", "paprika", "onions"]  # no range, no "to taste"
    have.fill("1900")
    assert ingredients(page) == [
        "1900 g beef, about 4.75 packs", "158.33–316.67 ml water", "3.17 tsp paprika", "9.5 onions", "Salt, to taste"]
    expect(page.get_by_text("Calculated for 12.67 servings (original: 4)")).to_be_visible()
    page.get_by_role("button", name="Round amounts").click()
    assert ingredients(page) == [
        "1900 g beef, about 5 packs", "160–315 ml water", "3 tsp paprika", "9.5 onions", "Salt, to taste"]
    page.reload()  # both choices are kept, also in the other versions
    assert ingredients(page)[2] == "3 tsp paprika"
    page.goto(f"{site}#/recipe/goulash/vegan")
    expect(page.get_by_text("Calculated for 12.67 servings")).to_be_visible()
    page.goto(f"{site}#/recipe/goulash")
    page.get_by_role("button", name="Fewer servings").click()
    expect(page.get_by_label("Number of servings")).to_have_value("12")
    page.get_by_text("I have a different amount").click()
    expect(have).to_have_value("1800")
    for typed in ("1.900", "1,900", "1900,0"):
        have.fill(typed)
        assert ingredients(page)[0].startswith("1900 g")
    select.select_option("onions")
    expect(have).to_have_value("9.5")
    have.fill("4,5")
    assert ingredients(page)[0].startswith("900 g")


def test_versions(open_page, site):
    page = open_page(site)
    page.get_by_role("button", name="Egg-free").click()
    page.get_by_role("link", name="Crêpes").click()
    expect(page.locator("h1")).to_have_text("Crêpes – Egg-free")
    assert page.url.endswith("#/recipe/crepes/egg-free")
    expect(page.locator(".ingredients li")).to_have_text(["Egg powderinstead of eggs"])
    expect(page.locator(".steps h3")).to_have_text(["Mix the Egg powder"])
    expect(page.locator(".notes").first).to_have_text("About Egg powder.")
    page.get_by_role("checkbox").check()
    picker = page.get_by_role("navigation", name="Version")
    picker.get_by_role("link", name="Original").click()
    expect(page.locator("h1")).to_have_text("Crêpes")
    expect(page.locator(".ingredients li")).to_have_count(2)
    expect(page.locator("input:checked")).to_have_count(0)  # each version has its own ticks
    expect(picker.locator("[aria-current]")).to_have_text("Original")
    page.goto(f"{site}#/recipe/curry")
    expect(picker).to_have_count(0)
    page.goto(f"{site}#/recipe/crepes/vegan")
    expect(page.locator("h1")).to_have_text("Version not found")


def test_recipe_page(open_page, site):
    page = open_page(site)
    page.get_by_role("link", name="Crêpes").click()
    expect(page.locator("h1")).to_have_text("Crêpes")
    expect(page.locator(".ingredients li").first).to_have_text("2–3 eggs, size L")
    expect(page.locator(".steps strong")).to_have_text("well")
    expect(page.locator(".notes")).to_have_text("<b>Not HTML</b>")
    expect(page.locator(".source")).to_contain_text("Updated 4 December 2026")
    expect(page.locator(".reminder")).to_be_visible()
    page.goto(f"{site}#/recipe/missing")
    expect(page.locator("h1")).to_have_text("Recipe not found")


def test_ticks_survive_reload_and_can_be_cleared(open_page, site):
    page = open_page(f"{site}#/recipe/crepes")
    clear = page.get_by_role("button", name="Clear all")
    expect(clear).to_be_hidden()
    page.get_by_role("checkbox").nth(1).check()
    page.reload()
    expect(page.get_by_role("checkbox").nth(1)).to_be_checked()
    expect(page.get_by_role("checkbox").nth(0)).not_to_be_checked()
    clear.click()
    expect(clear).to_be_hidden()
    page.reload()
    expect(page.get_by_role("checkbox").nth(1)).not_to_be_checked()


FAKE_DEVICE = """
window.log = [];
Object.defineProperty(navigator, "share", { value: async (data) => { log.push(data); } });
Object.defineProperty(navigator, "wakeLock", { value: { request: async () => {
  if (window.refuse) throw new DOMException("no", "NotAllowedError");
  log.push("on");
  return { released: false, release() { this.released = true; log.push("off"); } };
} } });
"""


def test_keep_screen_on(open_page, site):
    page = open_page(site)
    page.context.add_init_script(FAKE_DEVICE)
    page.goto(f"{site}?1#/recipe/crepes")
    button = page.get_by_role("button", name="Keep screen on")
    button.click()
    expect(button).to_have_attribute("aria-pressed", "true")
    page.get_by_role("link", name="All recipes").click()
    wait_until(page, "log.join() === 'on,off'")
    page.get_by_role("link", name="Curry").click()  # the choice is remembered
    wait_until(page, "log.join() === 'on,off,on'")
    button.click()
    wait_until(page, "log.join() === 'on,off,on,off'")
    page.evaluate("window.refuse = true")
    button.click()
    expect(page.get_by_text("did not allow this")).to_be_visible()
    expect(button).to_have_attribute("aria-pressed", "false")


def test_share(open_page, site):
    page = open_page(site)
    page.context.add_init_script(FAKE_DEVICE)
    page.goto(f"{site}?1#/recipe/crepes")
    page.get_by_role("button", name="Share").click()
    assert page.evaluate("log") == [{"title": "Crêpes", "url": f"{site}#/recipe/crepes"}]


def come_back_later(page, data):
    """Return to the open app after a while, with new data on the server."""
    requests = []

    def answer(route):
        requests.append(route.request.url)
        route.fulfill(json=data)

    page.route("**/recipes.json", answer)
    page.evaluate("""() => {
        window.before = true;
        const now = Date.now;
        Date.now = () => now() + 3600_000;
        document.dispatchEvent(new Event("visibilitychange"));
    }""")
    return requests


def test_new_recipe_appears_without_reload(open_page, site):
    page = open_page(site)
    expect(page.locator(".version")).to_have_text(f"App version {DATA['app']}")
    new = recipe("soup", "Soup", "soup", [], [{"name": "Water"}])
    come_back_later(page, {**DATA, "recipes": [*DATA["recipes"], new]})
    expect(page.locator(".card")).to_have_count(4)
    assert page.evaluate("window.before") is True


def test_new_app_version_reloads_once(open_page, site):
    page = open_page(f"{site}#/recipe/crepes", viewport={"width": 390, "height": 300})
    page.get_by_role("checkbox").first.check()
    page.evaluate("window.scrollTo(0, 200)")
    requests = come_back_later(page, {**DATA, "app": "newer"})
    wait_until(page, "!window.before && document.querySelector('h1')")
    page.wait_for_timeout(500)
    assert len(requests) == 2  # the check and one reload, no loop
    assert page.evaluate("window.scrollY") == 200
    expect(page.get_by_role("checkbox").first).to_be_checked()


def test_theme(open_page, site):
    page = open_page(site, color_scheme="dark")
    html = page.locator("html")
    expect(html).to_have_attribute("data-theme", "dark")
    page.get_by_label("Theme").select_option("light")
    page.reload()
    expect(html).to_have_attribute("data-theme", "light")


def test_print_uses_light_colors(open_page, site):
    page = open_page(f"{site}#/recipe/crepes", color_scheme="dark")
    page.emulate_media(media="print")
    assert page.evaluate("getComputedStyle(document.body).color") == "rgb(24, 29, 24)"
    expect(page.get_by_role("button", name="Share")).to_be_hidden()


def test_offline(open_page, site):
    page = open_page(f"{site}#/recipe/crepes", service_workers="allow")
    wait_until(page, "navigator.serviceWorker.controller")
    page.context.set_offline(True)
    page.reload()
    expect(page.locator("h1")).to_have_text("Crêpes")
    expect(page.locator(".stale")).to_be_visible()


def test_photos(open_page, site):
    page = open_page(site, viewport={"width": 390, "height": 800})
    covers = page.locator(".card img")
    expect(covers).to_have_count(2)  # the steak has none
    assert covers.evaluate_all("all => all.every((img) => img.src.includes('/images/small/'))")

    page.goto(f"{site}#/recipe/crepes")
    group = page.get_by_role("group", name="Photos")
    expect(group.get_by_role("img", name="Crêpes, photo 1 of 3")).to_be_visible()
    group.evaluate("el => { el.scrollLeft = el.scrollWidth; }")
    expect(group.get_by_role("img")).to_have_count(2)  # the missing one is gone
    first, second = group.get_by_role("img").all()
    assert group.evaluate("el => el.scrollWidth > el.clientWidth")
    assert not page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
    assert first.evaluate("img => img.clientWidth") > 250

    page.goto(f"{site}#/recipe/curry")
    expect(page.get_by_role("img", name="Curry", exact=True)).to_be_visible()
    expect(group).to_have_count(0)


def test_only_recent_photos_are_kept_offline(open_page, site):
    page = open_page(f"{site}#/recipe/crepes", service_workers="allow")
    wait_until(page, "navigator.serviceWorker.controller")
    kept = page.evaluate("""async () => {
        const urls = (folder, count) => Array.from({ length: count }, (_, i) => `images/${folder}curry.jpg?${i}`);
        for (const url of [...urls("small/", 205), ...urls("", 55), "images/curry.jpg?10"]) await fetch(url);
        const list = async (name) => (await (await caches.open(name)).keys()).map((key) => key.url.split("?")[1]);
        return [await list("celia-previews"), await list("celia-photos"), await list("celia-v1")];
    }""")
    assert kept[0] == [str(i) for i in range(5, 205)]
    assert kept[1] == [str(i) for i in range(5, 55) if i != 10] + ["10"]  # seen again, so it moves to the end
    page.context.set_offline(True)
    assert page.evaluate("fetch('images/curry.jpg?54').then((r) => r.ok)")


def test_german(open_page, site):
    page = open_page(f"{site}#/recipe/goulash", locale="de-AT")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    expect(page.locator("h1")).to_have_text("Gulasch")
    expect(page.locator(".warning")).to_contain_text("Gluten nicht geprüft.")
    expect(page.locator(".translation")).to_contain_text("noch nicht geprüft")
    expect(page.locator(".reminder")).to_have_text("Prüfe jedes Etikett auf Gluten, bei jedem Einkauf. Zutaten können sich ändern.")
    first = page.locator(".ingredients li").first
    expect(first).to_have_text("600 g Rindfleisch, etwa 1,5 Packungen")
    expect(page.locator(".source")).to_contain_text("Aktualisiert am 4. Dezember 2026")
    page.get_by_role("button", name="Mehr Portionen").click()
    expect(first).to_have_text("750 g Rindfleisch, etwa 1,88 Packungen")
    expect(page.locator(".ingredients li").nth(2)).to_have_text("1,25 TL Paprikapulver")
    expect(page.locator(".steps p")).to_contain_text("750 g Rindfleisch und 0,63 TL Salz")
    page.get_by_label("Anzahl Portionen").fill("2,5")
    expect(first).to_contain_text("375 g")
    page.goto(f"{site}#/recipe/goulash/vegan")
    expect(first).to_have_text("Räuchertofustatt Rindfleisch")
    page.goto(f"{site}#/recipe/curry")
    expect(page.locator("h1")).to_have_text("Curry")
    expect(page.locator(".translation")).to_have_text("Dieses Rezept ist noch nicht übersetzt.")
    expect(page.locator(".kitchen")).to_contain_text("Enthält Hafer.")


def test_language_button_is_remembered(open_page, site):
    page = open_page(f"{site}#/recipe/goulash", locale="fr-FR")
    html = page.locator("html")
    expect(html).to_have_attribute("lang", "en")
    page.locator(".ingredients input").first.check()
    page.get_by_role("button", name="Deutsch").click()
    expect(page.locator("h1")).to_have_text("Gulasch")
    expect(page.locator(".ingredients input").first).to_be_checked()
    page.reload()
    expect(page.locator("h1")).to_have_text("Gulasch")
    page.get_by_role("button", name="English").click()
    expect(page.locator("h1")).to_have_text("Goulash")
    expect(page.locator(".translation")).to_have_count(0)
    expect(page.locator(".reminder strong")).to_have_text("Check every label for gluten,")


def test_choice_wins_over_german_system(open_page, site):
    page = open_page(site, locale="de-DE")
    expect(page.locator("h1")).to_have_text("Glutenfreie Rezepte")
    page.get_by_role("button", name="English").click()
    page.reload()
    expect(page.locator("h1")).to_have_text("Gluten-free recipes")


def test_search_finds_both_languages(open_page, site):
    page = open_page(site)
    page.get_by_role("button", name="Show untested").click()
    for word in ("Rindfleisch", "beef", "Hauptgericht"):
        page.get_by_role("searchbox").fill(word)
        expect(page.locator(".card h2").first).to_have_text({"Hauptgericht": "Curry"}.get(word, "Goulash"))


def test_every_app_text_is_translated():
    code = (APP_DIR / "app.js").read_text(encoding="utf-8")
    page = (APP_DIR / "index.html").read_text(encoding="utf-8")
    german = set(re.findall(r'^  "((?:[^"\\]|\\.)*)":', (APP_DIR / "lang" / "de.js").read_text(encoding="utf-8"), re.M))
    fields = json.loads((ROOT / "schema" / "recipe.schema.json").read_text(encoding="utf-8"))["properties"]
    used = {text for call in re.findall(r"\bt\((.*)", code) for text in re.findall(r'"([^"]+)"', call.split("), h(")[0])
            if re.match(r"[A-Z{←]|[a-z]+ ", text)}
    used |= set(re.findall(r'data-t>([^<]+)<', page)) | set(CATEGORIES.values()) | UNITS | {"servings"}
    used |= {word.capitalize() for word in fields["difficulty"]["enum"] + fields["diet"]["items"]["enum"]}
    used |= set(re.findall(r'^  \w+: "([^"]+)",$', code.partition("const SOURCES")[2].partition("};")[0], re.M))
    assert used - german == set()
    assert german - used == set()


@pytest.mark.parametrize("locale", ["en-US", "de-DE"])
def test_real_recipes_fit_on_a_small_phone(open_page, tmp_path, locale):
    data = build(tmp_path / "dist")
    server, url = serve(tmp_path / "dist")
    page = open_page(url, viewport={"width": 320, "height": 640}, locale=locale)
    too_wide = "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    assert len(titles(page)) == len(data["recipes"])
    page.get_by_role("button", name="Show untested" if locale == "en-US" else "Ungetestete zeigen").click()
    assert len(titles(page)) == len(data["recipes"] + data["unchecked"])
    assert not page.evaluate(too_wide)
    for item in data["recipes"] + data["unchecked"]:
        page.goto(f"{url}#/recipe/{item['slug']}")
        expect(page.locator("h1")).to_have_text(item["title"] if locale == "en-US" else item["translations"]["de"]["title"])
        expect(page.locator(".steps li")).to_have_count(len(item["steps"]))
        page.get_by_role("button", name="More" if locale == "en-US" else "Mehr").click()
        page.get_by_text("I have a different amount" if locale == "en-US" else "Ich habe eine andere Menge").click()
        expect(page.locator("article")).not_to_contain_text("{")
        assert not page.evaluate(too_wide), item["slug"]
    server.shutdown()
