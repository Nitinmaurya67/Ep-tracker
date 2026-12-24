// Light or dark: as the device is set, unless this device was told otherwise on the Settings page.
// Loaded before the page is drawn, so that a dark screen never flashes white.
(() => {
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const chosen = () => { try { return JSON.parse(localStorage.theme || '"auto"'); } catch { return "auto"; } };
  window.paintTheme = () => { const c = chosen(); document.documentElement.dataset.theme = c === "auto" ? (dark.matches ? "dark" : "light") : c; };
  dark.addEventListener("change", window.paintTheme);
  window.paintTheme();
})();
