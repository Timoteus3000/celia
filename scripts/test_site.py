"""Tests for the website in a real browser. Run: python -m pytest scripts

Uses the browser that is already installed: Edge on Windows, Chrome elsewhere.
Most tests use the made-up recipes below, so editing the cookbook can't break them.
"""
import json
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from build_site import build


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


DATA = {
    "categories": {"main": "Main Dishes", "dessert": "Desserts", "soup": "Soups"},
    "recipes": [
        recipe("crepes", "Crêpes", "dessert", ["vegetarian"], [
            {"amount": "2-3", "name": "eggs", "note": "size L"}, {"amount": "30", "unit": "g", "name": "butter"}],
            images=["crepes.jpg", "crepes-2.jpg", "missing.jpg"],
            variants=[
                version("egg-free", "Egg-free", ["vegetarian", "egg-free"], "Egg powder", "eggs"),
                version("lactose-free", "Lactose-free", ["vegetarian", "lactose-free"], "Margarine", "butter"),
            ]),
        recipe("curry", "Curry", "main", ["vegan"], [{"amount": "1", "unit": "can", "name": "chickpeas"}], images=["curry.jpg"]),
        recipe("steak", "Steak", "main", ["lactose-free"], [{"amount": "2", "name": "steaks"}]),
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
        context = browser.new_context(**{"service_workers": "block", **options})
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


def test_real_recipes_fit_on_a_small_phone(open_page, tmp_path):
    data = build(tmp_path / "dist")
    server, url = serve(tmp_path / "dist")
    page = open_page(url, viewport={"width": 320, "height": 640})
    too_wide = "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    assert len(titles(page)) == len(data["recipes"])
    assert not page.evaluate(too_wide)
    for item in data["recipes"]:
        page.goto(f"{url}#/recipe/{item['slug']}")
        expect(page.locator("h1")).to_have_text(item["title"])
        expect(page.locator(".steps li")).to_have_count(len(item["steps"]))
        assert not page.evaluate(too_wide), item["slug"]
    server.shutdown()
