// Runs before the stylesheet in the signed-in shell and account frames.
(() => {
  const root = document.documentElement;
  if (!root.dataset.mvMode) return;
  const scheme = window.matchMedia("(prefers-color-scheme: dark)");
  const sync = () => {
    const choice = root.dataset.mvMode;
    const mode = choice === "light" || (choice === "system" && !scheme.matches) ? "light" : "dark";
    root.dataset.mvResolved = mode;
    document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", mode);
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", mode === "light" ? "#f5f6fa" : "#10161e");
  };
  sync();
  scheme.addEventListener("change", sync);
  new MutationObserver(sync).observe(root, { attributeFilter: ["data-mv-mode"] });
})();
