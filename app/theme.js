// Runs before the page is drawn, so the wrong theme never flashes.
(() => {
  const KEY = "celia-theme";
  const COLORS = { light: "#f5f8f3", dark: "#101510" };
  const systemDark = matchMedia("(prefers-color-scheme: dark)");

  let choice = "system";
  try {
    choice = localStorage.getItem(KEY) ?? "system";
  } catch {} // storage can be blocked; the system theme still works

  function apply() {
    const theme = choice === "system" ? (systemDark.matches ? "dark" : "light") : choice;
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]').content = COLORS[theme];
  }

  apply();
  systemDark.addEventListener("change", apply);

  document.addEventListener("DOMContentLoaded", () => {
    const select = document.getElementById("theme");
    select.value = choice;
    select.addEventListener("change", () => {
      choice = select.value;
      try {
        localStorage.setItem(KEY, choice);
      } catch {}
      apply();
    });
  });
})();
