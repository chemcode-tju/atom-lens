/* Loaded before styles so navigation does not flash the wrong theme. */
(() => {
  const key = "chemistry.appearance";
  const palettes = [
    "prism", "graphite", "ocean", "jade", "pine", "iris", "amber", "clay", "rose",
    "github", "tokyo-night", "catppuccin", "nord", "solarized", "atom-one",
  ];
  const system = matchMedia("(prefers-color-scheme: dark)");
  let current;
  function normalize(value) {
    return {
      mode: ["light", "dark", "system"].includes(value?.mode) ? value.mode : "system",
      fontSize: [14, 16, 18, 20].includes(value?.fontSize) ? value.fontSize : 14,
      uiPalette: palettes.includes(value?.uiPalette) ? value.uiPalette : "prism",
    };
  }
  function stored() {
    try { return JSON.parse(localStorage.getItem(key)); }
    catch { return null; }
  }
  function apply(value) {
    const settings = normalize(value);
    const dark = settings.mode === "dark" || (settings.mode === "system" && system.matches);
    const root = document.documentElement;
    const theme = dark ? "dark" : "light";
    if (root.dataset.theme === theme && current && Object.keys(settings).every(k => settings[k] === current[k])) {
      return { ...current };
    }
    current = settings;
    root.dataset.theme = theme;
    root.dataset.uiPalette = settings.uiPalette;
    root.style.setProperty("--reading-size", settings.fontSize + "px");
    document.dispatchEvent(new CustomEvent("atomlens-theme-change", {detail: {...settings, dark}}));
    return { ...current };
  }
  function save(value) {
    const settings = apply({...current, ...value});
    let persisted = false;
    try { localStorage.setItem(key, JSON.stringify(settings)); persisted = true; } catch {}
    // Desktop preferences live outside the ephemeral WebView origin. Only an
    // explicit edit should write them, even if Web Storage is unavailable.
    document.dispatchEvent(new CustomEvent("atomlens-appearance-save", {detail: settings}));
    return persisted;
  }
  globalThis.chemistryTheme = { read: () => ({...current}), apply, save };
  apply(stored());
  system.addEventListener("change", () => { if (current.mode === "system") apply(current); });
  addEventListener("storage", event => {
    if (event.key === key || event.key === null) apply(stored());
  });
})();
