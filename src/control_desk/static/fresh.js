// Loads the page again when you come back to it, so it never shows an old decision.

// "persisted" means the browser's Back button brought back a saved copy of the page.
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
// This covers returning to a tab that was left open behind another one.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") location.reload();
});
