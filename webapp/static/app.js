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

// Shows the outlines of the results while Search looks for them, with its lens going over them.
// The form is sent as always. Without this file, the browser shows that it is waiting.
const QUICK = 150, LONG = 60000;
const main = document.getElementById("content"), sky = main?.querySelector(".sky"), list = main?.querySelector(":scope > .wide");
if (sky && list) {
  const svg = (name, given) => {
    const part = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [key, value] of Object.entries(given)) part.setAttribute(key, value);
    return part;
  };
  // A live region has to exist before its words change, and must not be inside
  // the busy region whose updates a screen reader may otherwise hold back.
  const said = document.createElement("p");
  said.id = "search-waiting";
  said.className = "hidden";
  said.setAttribute("role", "status");
  main.before(said);
  let before = null, wait = 0;
  // Going back leads to the page as it was, not to outlines.
  const restore = () => {
    clearTimeout(wait);
    if (!before) return;
    sky.className = before.sky;
    list.replaceChildren(...before.list);
    main.removeAttribute("aria-busy");
    said.textContent = "";
    before = null;
  };
  const look = () => {
    before = { sky: sky.className, list: [...list.childNodes] };
    const results = document.createElement("ol"), lens = svg("svg", { viewBox: "0 0 92 92", class: "seeking" });
    for (let number = 0; number < 3; number++) {
      const item = document.createElement("li");
      item.append(...["h", "a", "t", "t", "s"].map((kind) => Object.assign(document.createElement("i"), { className: kind })));
      results.append(item);
    }
    lens.append(svg("path", { d: "M61 61 82 82", class: "handle" }), svg("circle", { cx: 38, cy: 38, r: 31, class: "rim" }), svg("path", { d: "M17 32a22 22 0 0 1 11-13", class: "shine" }));
    const path = document.createElement("div");
    path.append(lens);
    results.append(path);
    results.className = "results outlines";
    results.setAttribute("aria-hidden", "true");
    // The clouds of the first page are higher than those above the results.
    sky.className = `sky looking${sky.classList.contains("first") ? " high" : ""}`;
    main.setAttribute("aria-busy", "true");
    list.replaceChildren(results);
    said.textContent = "Searching";
    scrollTo(0, 0);
    // Nobody waits for ever, for example after the browser was told to stop.
    wait = setTimeout(restore, LONG);
  };
  addEventListener("submit", (event) => {
    const asks = new URL(event.target.action).pathname === "/" && event.target.elements.q;
    if (asks && !event.defaultPrevented && !before) { clearTimeout(wait); wait = setTimeout(look, QUICK); }
  });
  addEventListener("pagehide", restore);
}
