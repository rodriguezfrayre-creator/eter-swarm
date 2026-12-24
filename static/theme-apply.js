"use strict";
// Applies the preset and the user's overrides, then asks for readable derived colors.
window.createThemeApplier = function(themeSelect) {
  const root = document.documentElement, narrow = window.matchMedia?.("(max-width:760px)");
  let applied = "", custom = {};

  // The default preset changes its palette with the width. State pushes repeat the same theme.
  function refreshColors() {
    const key = [root.dataset.theme, root.style.getPropertyValue("--eter-c1"), JSON.stringify(custom), narrow?.matches].join("|");
    if (key === applied) return;
    applied = key;
    window.readableColors.apply(root, custom);
  }
  narrow?.addEventListener?.("change", refreshColors);

  return function applyTheme(themeName, eterTheme, customTheme) {
    root.setAttribute("data-theme", themeName || "sekai-eter");
    // Sekai uses the local font. Keep the optional display face for other themes.
    if (themeName && themeName !== "sekai-eter" && !document.getElementById("alternateFonts")) {
      const fonts = document.createElement("link");
      fonts.id = "alternateFonts";
      fonts.rel = "stylesheet";
      fonts.href = "https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap";
      document.querySelector('link[href="/static/sections.css"]').before(fonts);
    }
    themeSelect.value = themeName || "sekai-eter";
    if (eterTheme) {
      root.style.setProperty("--eter-c1", eterTheme.c1 || "#c08cf2");
      root.style.setProperty("--eter-c2", eterTheme.c2 || "#8ea3ff");
      root.style.setProperty("--eter-c3", eterTheme.c3 || "#ff75ac");
    }
    const ct = custom = customTheme || {};
    const map = [
      ["accent", "--accent"],
      ["accent2", "--accent-2"],
      ["bgCanvas", "--bg-canvas"],
      ["radiusPanel", "--radius-panel"],
      ["scrimOpacity", "--scrim-opacity"],
    ];
    map.forEach(([k, cssVar]) => {
      if (ct[k]) root.style.setProperty(cssVar, k === "radiusPanel" ? `${ct[k]}px` : ct[k]);
      else root.style.removeProperty(cssVar);
    });
    refreshColors();
  };
};
