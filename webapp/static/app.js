// Lets Search be installed and open without a connection. Everything works without this file too.
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/worker.js", { updateViaCache: "none" }).catch(() => {});
}
// Only a page that could not be opened has this link. It opens by itself when that is possible
// again. A search or a change is never repeated by itself.
if (document.getElementById("again")) {
  const tryAgain = (wait) => setTimeout(() => {
    history.replaceState({ wait: wait * 2 }, "");
    location.reload();
  }, wait);
  // A device often says that it is connected a moment before it is. So keep trying, less and
  // less often, and once a minute in the end.
  if (navigator.onLine) tryAgain(Math.min(history.state?.wait ?? 1000, 60000));
  addEventListener("online", () => tryAgain(500), { once: true });
}
