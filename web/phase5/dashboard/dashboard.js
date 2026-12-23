"use strict";
const $ = (id) => document.getElementById(id);
const limits = ["ndvi", "mndwi", "ndbi", "rgb", "ssim", "min_pixels"];
const fmt = (v, places = 2) =>
  v.toLocaleString("en-US", { maximumFractionDigits: places });
const dateLabel = (d) =>
  new Date(d.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
const box = $("dialog");
const icons = () => lucide.createIcons();
icons();
let busy = false,
  source = "map",
  catalog = null,
  library = null,
  current = null,
  focusBounds = null,
  category = 0,
  layerMode = "changes";
let changeLayer = null,
  beforeLayer = null,
  selectedBounds = null;
let divider = 50,
  draftBox = null,
  drawing = false,
  hotspot = null;
const areas = L.layerGroup(),
  pointers = L.layerGroup();
const units = { hectares: "ha", km2: "km²", acres: "acres", pixels: "px" };
const tones = ["Low", "Lower", "Standard", "Higher", "High"];
const presets = [
  [0.3, 0.25, 0.3, 0.23, 0.7, 4],
  [0.25, 0.2, 0.25, 0.19, 0.75, 4],
  [0.2, 0.15, 0.2, 0.15, 0.8, 4],
  [0.15, 0.1, 0.15, 0.11, 0.85, 4],
  [0.1, 0.05, 0.1, 0.07, 0.9, 4],
];
const map = L.map("map", {
  zoomControl: false,
  worldCopyJump: true,
  minZoom: 0.25,
  zoomSnap: 0.1,
  zoomAnimation: false,
});
function worldView() {
  map.fitBounds(
    [
      [-55, -180],
      [75, 180],
    ],
    { animate: false },
  );
}
worldView();
const basemap = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution:
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
function tileMessage(text) {
  $("tileState").textContent = text;
  $("tileState").hidden = !text;
}
function checkMap() {
  const loaded = !!document.querySelector(".leaflet-tile-loaded");
  tileMessage(
    loaded ? "" : "Basemap unavailable. Use coordinates or a saved pair.",
  );
}
basemap.on("tileload", () => tileMessage(""));
basemap.on("load", checkMap);
setTimeout(checkMap, 12000);
L.control.zoom({ position: "topright" }).addTo(map);
L.control.scale({ imperial: false }).addTo(map);
const marker = L.layerGroup().addTo(map),
  layers = L.layerGroup().addTo(map);
areas.addTo(map);
pointers.addTo(map);
new ResizeObserver(() => {
  map.invalidateSize();
  if (current) {
    if (hotspot === null) fit();
    else zoomSpot(hotspot);
    updateDivider();
  }
}).observe($("map"));
function error(text) {
  $("error").textContent = text;
  $("errorBox").hidden = !text;
}
$("dismiss").onclick = () => error("");
function statusText() {
  $("connection").textContent = busy
    ? "Working…"
    : current
      ? "Analysis complete"
      : library
        ? "Local server online"
        : "Server unavailable";
}
function lock(flag) {
  busy = flag;
  for (const id of [
    "inputs",
    "history",
    "back",
    "replace",
    "draw",
    "apply",
    "confirmRegion",
    "quickDraw",
    "clearRegion",
    "undo",
    "sensitivity",
  ])
    $(id).disabled = flag;
  for (const input of $("thresholds").querySelectorAll("input"))
    input.disabled = flag;
  statusText();
}
function stage(text, progress, description = "") {
  $("progress").hidden = !text;
  $("stage").textContent = text;
  $("progressText").textContent = description;
  if (progress == null) $("bar").removeAttribute("value");
  else $("bar").value = progress;
}
async function api(path, data) {
  let response;
  try {
    response = await fetch(
      "/api/" + path,
      data === undefined
        ? {}
        : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data),
          },
    );
  } catch {
    throw Error(
      "Cannot reach GeoNex. Check the terminal, then refresh this page.",
    );
  }
  const value = await response.json();
  if (!response.ok)
    throw Error(
      Array.isArray(value.detail)
        ? value.detail.map((e) => e.msg).join(". ")
        : value.detail || "Request failed.",
    );
  return value;
}
async function task(fn) {
  if (busy) return;
  lock(true);
  error("");
  try {
    await fn();
  } catch (e) {
    error(e.message);
  } finally {
    stage("");
    lock(false);
  }
}
function selectPoint(lat, lon, zoom, roi = null) {
  marker.clearLayers();
  const dy = 2.5 / 111.32,
    dx = dy / Math.cos((lat * Math.PI) / 180);
  focusBounds = roi
    ? boxFromArray(roi)
    : L.latLngBounds([
        [lat - dy, lon - dx],
        [lat + dy, lon + dx],
      ]);
  L.rectangle(focusBounds, {
    weight: 2,
    color: "#006d5e",
    fillColor: "#33cbbb",
    fillOpacity: 0.12,
  }).addTo(marker);
  L.circleMarker(focusBounds.getCenter(), {
    radius: 6,
    color: "white",
    weight: 2,
    fillOpacity: 1,
    fillColor: "#007468",
  }).addTo(marker);
  $("hint").textContent = roi
    ? areaCenter({ roi }) + " · Saved region"
    : lat.toFixed(5) + "°, " + lon.toFixed(5) + "° · 5 km square";
  if (zoom) fit();
}
function fit() {
  const bounds = selectedBounds || focusBounds;
  if (bounds)
    map.fitBounds(bounds, {
      paddingTopLeft: current ? [16, 44] : [20, 26],
      paddingBottomRight: current ? [16, 52] : [20, 26],
      animate: false,
      maxZoom: 19,
    });
  else worldView();
  updateDivider();
}
$("focus").onclick = () => {
  clearSpot();
  fit();
};
function clearSearch() {
  catalog = null;
  marker.clearLayers();
  focusBounds = null;
  $("matched").hidden = true;
  $("settings").hidden = true;
  $("hint").textContent = "Click to select a location";
  $("find").innerHTML = '<i data-lucide="search"></i>Find scenes';
  $("find").className = "primary wide";
  icons();
  error("");
}
function coordinates(lat, lon, zoom) {
  clearSearch();
  $("lat").value = lat.toFixed(6);
  $("lon").value = lon.toFixed(6);
  selectPoint(lat, lon, zoom);
}
function enteredPoint() {
  // Source switches temporarily disable the fieldset, bypassing checkValidity().
  // valueAsNumber keeps an empty field distinct from an explicitly entered zero.
  const lat = $("lat").valueAsNumber;
  const lon = $("lon").valueAsNumber;
  if (
    !Number.isFinite(lat) ||
    !Number.isFinite(lon) ||
    Math.abs(lat) > 85 ||
    Math.abs(lon) > 180
  )
    return null;
  return { lat, lon };
}
map.on("click", (e) => {
  if (busy || current || source !== "map") return;
  const { lat, lng } = e.latlng.wrap();
  if (Math.abs(lat) <= 85) coordinates(lat, lng, false);
});
$("search").oninput = (e) => {
  if (e.target.id === "file") return;
  clearSearch();
  const point = enteredPoint();
  if (point) selectPoint(point.lat, point.lon, false);
};
$("example").onclick = () => {
  $("before").value = "2024-01";
  $("after").value = "2025-01";
  coordinates(12.9716, 77.5946, true);
};
$("import").onclick = () => $("file").click();
$("file").onchange = () => {
  const f = $("file").files[0];
  $("file").value = "";
  if (!f) return;
  task(async () => {
    clearSearch();
    stage("Verifying the saved pair…");
    if (f.size > 2000000) throw Error("Select the Phase 1 pair.json file.");
    let pair;
    try {
      pair = JSON.parse(await f.text());
    } catch {
      throw Error("Select a valid Phase 1 pair.json file.");
    }
    showCatalog(await api("inspect", pair));
  });
};
function pairDetails() {
  const pair = catalog.pairs[+$("pairs").value];
  $("sceneInfo").replaceChildren();
  for (const key of ["before", "after"]) {
    const r = pair[key],
      row = document.createElement("div"),
      link = document.createElement("a"),
      cloud = document.createElement("span");
    row.className = "row split";
    link.textContent = dateLabel(r.date);
    const jump = document.createElement("i");
    jump.dataset.lucide = "arrow-up-right";
    link.append(jump);
    link.className = "link";
    link.title = r.id;
    link.href =
      "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/" +
      encodeURIComponent(r.id);
    link.target = "_blank";
    link.rel = "noopener";
    cloud.textContent = fmt(r.cloud, 3) + "% cloud";
    row.append(link, cloud);
    $("sceneInfo").append(row);
  }
  icons();
}
function showCatalog(data) {
  catalog = data;
  const q = data.query;
  for (const key of ["lat", "lon", "before", "after"]) $(key).value = q[key];
  selectPoint(q.lat, q.lon, true);
  if (!data.pairs.length)
    throw Error(
      "No complete shared tile for this location and these months. Move the point or try other dates.",
    );
  $("pairs").replaceChildren();
  data.pairs.forEach(({ before, after }, i) =>
    $("pairs").add(
      new Option(before.date + " → " + after.date + " · " + before.tile, i),
    ),
  );
  $("matchTitle").textContent =
    data.pairs.length +
    " matching " +
    (data.pairs.length === 1 ? "pair" : "pairs");
  $("matched").hidden = false;
  $("settings").hidden = false;
  $("find").className = "wide";
  $("find").innerHTML = '<i data-lucide="refresh-cw"></i>Search again';
  icons();
  pairDetails();
  requestAnimationFrame(() => $("run").scrollIntoView({ block: "nearest" }));
}
$("pairs").onchange = pairDetails;
$("search").onsubmit = (e) => {
  e.preventDefault();
  const point = enteredPoint();
  if (!point) return error("Click the map or enter both coordinates.");
  const q = {
    ...point,
    before: $("before").value,
    after: $("after").value,
  };
  clearSearch();
  if (q.before >= q.after) return error("Select a later month for After.");
  selectPoint(q.lat, q.lon, true);
  task(async () => {
    stage("Finding Sentinel-2 scenes…");
    showCatalog(await api("search", q));
  });
};
function areaCenter(scene) {
  if (!scene.roi) return pointText(scene.center);
  const c = boxFromArray(scene.roi).getCenter();
  return pointText({ lat: c.lat, lon: c.lng });
}
function pointText(p) {
  return p.lat.toFixed(4) + "°, " + p.lon.toFixed(4) + "°";
}
async function refreshHistory() {
  library = await api("history");
  statusText();
  return library;
}
function selectSaved() {
  const pair = library.processed.find((r) => r.id === $("savedPairs").value);
  $("settings").hidden = !pair;
  if (!pair) {
    $("hint").textContent = "Choose From map to get imagery";
    $("savedInfo").textContent =
      "No processed pairs yet. Use From map to run an analysis.";
    return;
  }
  selectPoint(pair.center.lat, pair.center.lon, true, pair.roi);
  $("savedInfo").textContent =
    areaCenter(pair) +
    " · " +
    fmt(pair.valid_pct) +
    "% usable. Uses existing aligned images without another download.";
}
$("savedPairs").onchange = selectSaved;
async function setSource(value, chosen = null) {
  clearSearch();
  source = value;
  $("search").hidden = source !== "map";
  $("savedBox").hidden = source === "map";
  $("fresh").classList.toggle("active", source === "map");
  $("local").classList.toggle("active", source !== "map");
  $("privacy").hidden = source !== "map";
  if (source === "local") {
    await refreshHistory();
    $("savedPairs").replaceChildren();
    for (const p of library.processed) {
      $("savedPairs").add(
        new Option(
          p.before +
            " → " +
            p.after +
            " · " +
            areaCenter(p) +
            (p.roi ? " (region)" : "") +
            " · " +
            p.id.slice(-5),
          p.id,
        ),
      );
    }
    if (chosen) $("savedPairs").value = chosen;
    selectSaved();
  } else {
    const point = enteredPoint();
    map.invalidateSize({ animate: false });
    if (point) selectPoint(point.lat, point.lon, true);
    else worldView();
  }
}
$("fresh").onclick = () => task(() => setSource("map"));
$("local").onclick = () => task(() => setSource("local"));
function options() {
  const o = {};
  for (const name of limits) {
    if (!$(name).checkValidity()) {
      $("thresholds").open = true;
      $(name).reportValidity();
      return null;
    }
    o[name] = +$(name).value;
  }
  return o;
}
async function poll(id) {
  sessionStorage.setItem("pending", id);
  while (true) {
    let j;
    try {
      j = await api("jobs/" + id);
    } catch (e) {
      if (e.message === "Unknown job.") sessionStorage.removeItem("pending");
      throw e;
    }
    if (j.status === "complete") {
      sessionStorage.removeItem("pending");
      await openResult(j.run_id);
      return;
    }
    if (j.status === "failed") {
      sessionStorage.removeItem("pending");
      throw Error(j.stage + " — " + j.error);
    }
    stage(
      j.stage,
      j.progress,
      "You can refresh this tab while the server is running.",
    );
    await new Promise((r) => setTimeout(r, 1100));
  }
}
$("run").onclick = () => {
  const thresholds = options();
  if (!thresholds) return;
  const request =
    source === "map"
      ? { search_id: catalog.search_id, choice: +$("pairs").value }
      : { processed: $("savedPairs").value };
  task(async () => {
    stage("Submitting analysis…");
    const job = await api("analyze", { ...request, thresholds });
    await poll(job.id);
  });
};
// Map view. The comparison uses the server's projected images, on identical bounds.
function show(id, visible) {
  $(id).hidden = !visible;
}
function txt(id, val) {
  $(id).textContent = val;
}
function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}
function imageOverlay(url, opacity, zIndex) {
  const img = L.imageOverlay(url, focusBounds, {
    opacity,
    zIndex,
    interactive: false,
  });
  img.on("error", () =>
    error("Map image unavailable. Check your server or open the full report."),
  );
  return img.addTo(layers);
}
function updateDivider() {
  if (!beforeLayer || !current || layerMode !== "compare") return;
  const at = (map.getSize().x * divider) / 100;
  const west = map.latLngToContainerPoint(focusBounds.getNorthWest()).x;
  const east = map.latLngToContainerPoint(focusBounds.getSouthEast()).x;
  // Keep the screen divider fixed as the georeferenced image moves underneath.
  const edge = Math.max(0, Math.min(east - west, at - west));
  beforeLayer.getElement().style.clipPath =
    "inset(0 calc(100% - " + edge + "px) 0 0)";
  $("divider").style.left = divider + "%";
  $("divider").setAttribute("aria-valuenow", String(Math.round(divider)));
}
map.on("move zoom resize viewreset", updateDivider);
const seam = $("divider");
function splitAt(event) {
  const rect = $("map").getBoundingClientRect();
  divider = Math.max(
    0,
    Math.min(100, (100 * (event.clientX - rect.left)) / rect.width),
  );
  updateDivider();
}
seam.onpointerdown = (e) => {
  seam.setPointerCapture(e.pointerId);
  splitAt(e);
};
seam.onpointermove = (e) => {
  if (seam.hasPointerCapture(e.pointerId)) splitAt(e);
};
seam.onkeydown = (e) => {
  const value = {
    ArrowLeft: divider - 2,
    ArrowRight: divider + 2,
    Home: 0,
    End: 100,
  }[e.key];
  if (value === undefined) return;
  e.preventDefault();
  divider = Math.max(0, Math.min(100, value));
  updateDivider();
};
seam.ondblclick = () => {
  divider = 50;
  updateDivider();
};
function setMode(mode) {
  if (!current) return;
  layerMode = mode;
  for (const b of document.querySelectorAll("[data-mode]")) {
    b.classList.toggle("active", b.dataset.mode === mode);
    b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
  }
  if (mode !== "changes") category = 0;
  for (const b of document.querySelectorAll("[data-code]")) {
    b.classList.toggle("active", +b.dataset.code === category);
    b.setAttribute("aria-pressed", String(+b.dataset.code === category));
  }
  const isChange = mode === "changes";
  const base = "/api/results/" + current.id + "/layer/";
  const item = current.stats.categories[category];
  txt(
    "layerCaption",
    isChange
      ? category
        ? item.category
        : "All flagged pixels"
      : (mode === "before" ? "Before · " : "After · ") +
          dateLabel(
            current.stats.phase3[mode === "before" ? "before" : "after"]
              .datetime,
          ),
  );
  $("keyColor").style.background = category
    ? item.color
    : "linear-gradient(120deg,#2cdd91 0 33%,#ff4f72 33% 66%,#34a6ff 66%)";
  show("removeFilter", !!category);
  show("keyColor", isChange);
  show("opacityBox", isChange);
  show("overlayKey", mode !== "compare");
  show("swipe", mode === "compare");
  layers.clearLayers();
  beforeLayer = null;
  changeLayer = null;
  imageOverlay(base + (mode === "before" ? "before" : "after"), 1, 1);
  if (isChange)
    changeLayer = imageOverlay(
      base + "changes?category=" + category,
      $("opacity").value / 100,
      2,
    );
  if (mode === "compare") {
    beforeLayer = imageOverlay(base + "before", 1, 2);
    beforeLayer.on("load", updateDivider);
    updateDivider();
  }
  txt(
    "filterTip",
    category
      ? item.category +
          " · " +
          fmt(item.percent_valid, 3) +
          "% of usable area. Totals cover all categories."
      : current.stats.changed.pixels
        ? "Select a category to isolate it on the map."
        : "No change was flagged at these thresholds.",
  );
}
function selectCategory(i) {
  if (drawing) stopDrawing();
  if (hotspot !== null) {
    clearSpot();
    fit();
  }
  category = category === i ? 0 : i;
  setMode("changes");
  if (matchMedia("(max-width: 780px)").matches)
    $("mapShell").scrollIntoView({ block: "center" });
}
for (const b of document.querySelectorAll("[data-mode]"))
  b.onclick = () => setMode(b.dataset.mode);
$("opacity").oninput = () => {
  txt("opct", $("opacity").value + "%");
  if (changeLayer) changeLayer.setOpacity($("opacity").value / 100);
};
$("clearFilter").onclick = $("removeFilter").onclick = () => selectCategory(0);

// Regions are submitted to Phase 5 in WGS84. The server selects valid cell centers.
const surface = $("drawSurface");
let anchor = null,
  pressed = null;
function boxFromArray(b) {
  return L.latLngBounds([
    [b[1], b[0]],
    [b[3], b[2]],
  ]);
}
function draftSize(b) {
  const w = b.getNorthWest().distanceTo(b.getNorthEast()),
    h = b.getNorthWest().distanceTo(b.getSouthWest());
  return [Math.round(w), Math.round(h)];
}
function rectangle(b, temporary) {
  areas.clearLayers();
  if (b)
    L.rectangle(b, {
      color: temporary ? "#ffe476" : "#5ce8cc",
      weight: 2,
      dashArray: temporary ? "6 4" : null,
      fillOpacity: temporary ? 0.09 : 0,
      interactive: false,
    }).addTo(areas);
}
function paintRegion() {
  const r = current.stats.phase3;
  const bounds = draftBox || (r.roi ? boxFromArray(r.roi) : null);
  rectangle(bounds, !!draftBox);
  const size = bounds
    ? draftSize(bounds)
        .map((n) => fmt(n, 0))
        .join(" × ") + " m"
    : "5 × 5 km";
  txt(
    "extent",
    (draftBox ? "Selected" : r.roi ? "Analysed region" : "Full scene crop") +
      " · " +
      size,
  );
  txt("dimensions", size);
  show("draft", !!draftBox && !drawing);
  show("clearRegion", !!draftBox);
  txt("applyText", draftBox ? "Analyse region" : "Reanalyse");
  txt(
    "runNote",
    draftBox ? "Saves a new region and result" : "Uses the saved imagery",
  );
  show("quickDraw", !r.roi && !drawing);
  $("draw").innerHTML = r.roi
    ? '<i data-lucide="expand"></i>Analyse full crop'
    : drawing
      ? '<i data-lucide="x"></i>Cancel drawing'
      : '<i data-lucide="square-dashed"></i>' +
        (draftBox ? "Redraw region" : "Draw region");
  icons();
}
function stopDrawing() {
  drawing = false;
  anchor = null;
  pressed = null;
  show("drawSurface", false);
  show("drawHelp", false);
  $("mapShell").classList.remove("drawing");
  if (current) paintRegion();
}
function startDrawing() {
  if (drawing) {
    stopDrawing();
    return;
  }
  if (!current || busy || current.stats.phase3.roi) return;
  clearSpot();
  if (!map.getBounds().intersects(focusBounds)) fit();
  drawing = true;
  anchor = null;
  pressed = null;
  $("mapShell").classList.add("drawing");
  $("mapShell").scrollIntoView({ block: "nearest" });
  show("drawSurface", true);
  show("drawHelp", true);
  paintRegion();
  txt("drawHint", "Drag a box or tap two corners inside the image.");
}
function pointerLocation(event) {
  const ll = map.mouseEventToLatLng(event);
  return L.latLng(
    Math.max(focusBounds.getSouth(), Math.min(focusBounds.getNorth(), ll.lat)),
    Math.max(focusBounds.getWest(), Math.min(focusBounds.getEast(), ll.lng)),
  );
}
surface.onpointerdown = (e) => {
  if (pressed || e.button !== 0) return;
  if (!anchor && !focusBounds.contains(map.mouseEventToLatLng(e))) {
    txt("drawHint", "Start inside the satellite image.");
    return;
  }
  surface.setPointerCapture(e.pointerId);
  pressed = { id: e.pointerId, second: !!anchor };
  if (!anchor) anchor = pointerLocation(e);
};
surface.onpointermove = (e) => {
  if (!anchor || (pressed && pressed.id !== e.pointerId)) return;
  rectangle(L.latLngBounds(anchor, pointerLocation(e)), true);
};
surface.onpointerup = (e) => {
  if (pressed?.id !== e.pointerId) return;
  const box = L.latLngBounds(anchor, pointerLocation(e)),
    second = pressed.second;
  pressed = null;
  const dims = draftSize(box);
  if (Math.min(...dims) < 20) {
    txt(
      "drawHint",
      second
        ? "Choose a corner at least 20 m away on each axis."
        : "Tap the opposite corner.",
    );
    return;
  }
  draftBox = box;
  stopDrawing();
};
surface.onpointercancel = stopDrawing;
$("quickDraw").onclick = startDrawing;
$("cancelDraw").onclick = stopDrawing;
$("undo").onclick = $("clearRegion").onclick = () => {
  draftBox = null;
  stopDrawing();
};
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && drawing) stopDrawing();
});
$("draw").onclick = () =>
  current.stats.phase3.roi ? analyseAgain(true) : startDrawing();
function updatePreset() {
  const idx = presets.findIndex((v) =>
    v.every((n, i) => n === +$(limits[i]).value),
  );
  if (idx >= 0) $("sensitivity").value = idx;
  txt("preset", idx < 0 ? "Custom" : tones[idx]);
  $("sensitivity").setAttribute(
    "aria-valuetext",
    idx < 0 ? "Custom thresholds" : tones[idx],
  );
}
$("sensitivity").oninput = () => {
  presets[+$("sensitivity").value].forEach((v, i) => ($(limits[i]).value = v));
  updatePreset();
};
$("thresholds").oninput = updatePreset;
function analyseAgain(full = false) {
  if (busy || !current) return;
  if (drawing) stopDrawing();
  const thresholds = options();
  if (!thresholds) return;
  const processed = full ? current.stats.phase3.parent : current.stats.source;
  if (!processed)
    return error(
      "The original pair is missing. Open a full image from Saved runs.",
    );
  const request = { processed, thresholds };
  const b = draftBox;
  if (b && !full)
    request.roi = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
  task(async () => {
    stage("Submitting analysis…");
    const job = await api("analyze", request);
    await poll(job.id);
  });
}
$("apply").onclick = $("confirmRegion").onclick = () => analyseAgain();

// All totals, category colors and pixel counts come from the saved analysis.
function formatArea(row) {
  const key = $("unit").value;
  const value =
    key === "pixels"
      ? row.pixels
      : (row[key] ??
        (row.pixels * current.stats.pixel_m2) /
          { hectares: 10000, acres: 4046.8564224, km2: 1e6 }[key]);
  return (
    fmt(value, key === "km2" ? 4 : key === "pixels" ? 0 : 2) + " " + units[key]
  );
}
function renderStats() {
  const s = current.stats,
    r = s.phase3;
  txt("area", formatArea(s.changed));
  txt("share", fmt(s.changed.percent_valid, 3) + "% flagged");
  txt(
    "coverage",
    formatArea(s.valid) +
      " analysed · " +
      fmt(s.changed.pixels, 0) +
      " flagged pixels",
  );
  $("chart").replaceChildren();
  $("categoryList").replaceChildren();
  for (const c of s.categories.slice(1).sort((a, b) => b.pixels - a.pixels)) {
    const row = node("button"),
      dot = node("i"),
      value = node("b", formatArea(c));
    const percent = s.changed.pixels ? (100 * c.pixels) / s.changed.pixels : 0;
    dot.style.background = c.color;
    row.append(dot, node("span", c.category), value);
    row.disabled = !c.pixels;
    row.dataset.code = c.code;
    row.setAttribute("aria-pressed", String(c.code === category));
    row.classList.toggle("active", c.code === category);
    row.title =
      c.category +
      " · " +
      fmt(c.pixels, 0) +
      " pixels · " +
      fmt(percent, 2) +
      "% of flagged area";
    row.onclick = () => selectCategory(c.code);
    $("categoryList").append(row);
    if (c.pixels) {
      const segment = node("button");
      segment.style.width = percent + "%";
      segment.style.background = c.color;
      segment.dataset.code = c.code;
      segment.title = row.title;
      segment.setAttribute("aria-label", row.title);
      segment.setAttribute("aria-pressed", String(c.code === category));
      segment.classList.toggle("active", c.code === category);
      segment.onclick = row.onclick;
      $("chart").append(segment);
    }
  }
  $("qualityText").replaceChildren(
    node("span", "Usable coverage"),
    node("b", fmt(100 * r.valid_fraction, 2) + "%"),
  );
  $("validBar").value = r.valid_fraction;
  txt(
    "caution",
    (r.valid_fraction < 0.5 ? "Low coverage. Try a clearer pair. " : "") +
      "Flags include uncertain and appearance-only changes. " +
      (current.validation
        ? "Check the reference sample."
        : "Verify against independent observations."),
  );
  $("caution").classList.toggle("warn", r.valid_fraction < 0.5);
  renderHotspots();
}
$("unit").onchange = () => {
  if (current) renderStats();
};
function clearSpot() {
  if (current) $("report").href = "./reports/?run=" + current.id;
  impactLink.textContent = "Explore impact";
  hotspot = null;
  pointers.clearLayers();
  show("homeView", false);
  for (const b of $("hotList").children) b.classList.remove("picked");
}
function zoomSpot(i) {
  if (!current || !current.hotspots[i]) return;
  clearSpot();
  const h = current.hotspots[i],
    latlng = L.latLng(h.center.lat, h.center.lon);
  const width = h.bbox[2] - h.bbox[0],
    height = h.bbox[3] - h.bbox[1];
  // The API bbox is in pixel coordinates, not WGS84. Use it only for an appropriate zoom level.
  const metres = Math.max(
    500,
    Math.max(width, height) * Math.sqrt(current.stats.pixel_m2) * 2.3,
  );
  map.fitBounds(latlng.toBounds(metres), {
    maxZoom: 18,
    padding: [20, 36],
    animate: false,
  });
  L.circleMarker(latlng, {
    radius: 12,
    color: "white",
    weight: 2,
    fillOpacity: 0,
    interactive: false,
    className: "target",
  }).addTo(pointers);
  hotspot = i;
  $("report").href = "./reports/?run=" + current.id + "&patch=" + h.patch;
  impactLink.textContent = "Inspect this hotspot";
  show("homeView", true);
  $("hotList").children[i].classList.add("picked");
}
const impactLink = node("button", "Explore impact", "primary wide");
impactLink.id = "openImpact";
impactLink.style.cssText = "margin:8px 0 2px;height:35px;font-size:13px";
$("chart").parentElement.insertBefore(
  impactLink,
  $("chart").previousElementSibling,
);
impactLink.onclick = () => {
  if (!current || busy) return;
  const params = new URLSearchParams({ run: current.id });
  if (hotspot !== null && current.hotspots[hotspot]?.patch)
    params.set("patch", current.hotspots[hotspot].patch);
  location.assign("./impact/?" + params);
};
function renderHotspots() {
  const hot = current.hotspots;
  txt("spotCount", hot.length);
  $("hotList").replaceChildren();
  hot.forEach((h, i) => {
    const el = node("button");
    el.classList.toggle("picked", hotspot === i);
    const dot = node("i");
    dot.style.background = current.stats.categories[h.code].color;
    const arrow = node("span"),
      icon = node("i");
    icon.dataset.lucide = "arrow-up-right";
    arrow.append(icon);
    el.append(
      node("small", String(i + 1).padStart(2, "0")),
      dot,
      node("span", h.category),
      node("small", pointText(h.center), "coords"),
      node("b", formatArea(h)),
      arrow,
    );
    el.title = "Zoom to " + pointText(h.center) + " · " + h.pixels + " pixels";
    el.onclick = () => {
      if (drawing) stopDrawing();
      category = h.code;
      setMode("changes");
      zoomSpot(i);
      $("mapShell").scrollIntoView({ block: "nearest" });
    };
    $("hotList").append(el);
  });
  icons();
  txt(
    "hotInfo",
    hot.length
      ? "Up to 10 patches by area · 16 or more connected pixels of one category."
      : "No patches with 16 or more connected pixels in a single category.",
  );
}
$("homeView").onclick = () => {
  clearSpot();
  category = 0;
  setMode("changes");
  fit();
};
function showTab(validation) {
  show("regions", !validation);
  show("validation", validation);
  $("validationTab").setAttribute("aria-pressed", String(validation));
  $("hotTab").setAttribute("aria-pressed", String(!validation));
}
$("hotTab").onclick = () => showTab(false);
$("validationTab").onclick = () => showTab(true);
function validation() {
  const v = current.validation,
    panel = $("validation");
  panel.replaceChildren();
  const actions = node("div", undefined, "row");
  const review = node("button", "Label pixels", "primary");
  const target = "./validate/?run=" + encodeURIComponent(current.id);
  review.onclick = () => location.assign(target);
  const second = node("button", v ? "View scores" : "Upload mask", "outline");
  second.style.width = "auto";
  second.onclick = () => location.assign(target + (v ? "#scores" : "#import"));
  actions.append(review, second);
  actions.style.marginBottom = "10px";
  panel.append(actions);
  if (!v) {
    panel.append(
      node("strong", "No reference labels for this run"),
      node(
        "p",
        "Accuracy is unavailable. Usable coverage only measures how much of the region passed screening. Independent reference labels are needed to evaluate detection.",
      ),
    );
    return;
  }
  const grid = node("div", undefined, "metrics");
  for (const name of ["accuracy", "precision", "recall", "F1", "IoU"]) {
    const pair = node("div");
    pair.append(
      node("small", name),
      node("b", v[name] === null ? "N/A" : fmt(100 * v[name], 2) + "%"),
    );
    grid.append(pair);
  }
  panel.append(
    node(
      "strong",
      fmt(v.samples, 0) +
        " reference pixels · " +
        fmt(v.coverage * 100, 3) +
        "% of usable pixels",
    ),
    grid,
    node("p", v.note),
  );
}
function dialog(title) {
  $("list").replaceChildren();
  txt("dialogTitle", title);
  box.showModal();
}
$("close").onclick = () => box.close();
function fileLink(key, name) {
  const a = node("a", name);
  a.href = "/api/results/" + current.id + "/export/" + key;
  if (key === "pdf" && hotspot !== null && current.hotspots[hotspot]?.patch)
    a.href += "?patch=" + current.hotspots[hotspot].patch;
  a.download = "";
  const icon = node("i");
  icon.dataset.lucide = "download";
  a.append(icon);
  $("list").append(a);
}
$("export").onclick = () => {
  dialog("Export files");
  if (current.pdf_issue)
    $("list").append(node("p", "PDF unavailable. " + current.pdf_issue));
  for (const [key, name] of Object.entries({
    pdf: "Environmental report · PDF",
    html: "Original interactive report · HTML",
    csv: "Area table · CSV",
    json: "Statistics · JSON",
    png: "Change map · PNG",
    tif: "Label mask · GeoTIFF",
    alignment: "Alignment check · PNG",
    before: "Before · PNG",
    after: "After · PNG",
    overlay: "Change overlay · PNG",
    ndvi: "NDVI · GeoTIFF",
    mndwi: "MNDWI · GeoTIFF",
    ndwi: "NDWI · GeoTIFF",
    ndbi: "NDBI · GeoTIFF",
    evidence: "Detection evidence · GeoTIFF",
    validation: "Validation · JSON",
  })) {
    if (current.exports.includes(key)) fileLink(key, name);
  }
  icons();
};
$("quality").onclick = () => {
  const s = current.stats,
    r = s.phase3;
  dialog("Data quality");
  const p = $("list");
  p.append(
    node(
      "p",
      fmt(s.valid.pixels) +
        " of " +
        fmt(r.footprint_pixels) +
        " pixels passed screening on both dates. " +
        fmt(r.footprint_pixels - s.valid.pixels) +
        " pixels were excluded.",
    ),
  );
  p.append(
    node(
      "p",
      fmt(s.same_image_changed_pixels) +
        " pixels flagged in the same-image check. " +
        r.registration,
    ),
  );
  if (r.roi)
    p.append(
      node(
        "p",
        "Areas only include valid pixel centers inside the selected box and original crop.",
      ),
    );
  for (const message of current.warnings) p.append(node("p", message));
  fileLink("alignment", "Download alignment check");
  icons();
};
$("meta").onclick = () => {
  const r = current.stats.phase3;
  dialog("Scene details");
  const p = $("list");
  p.append(
    node("p", "Sentinel-2 L2A · " + areaCenter(r) + " · " + r.bands.join(", ")),
  );
  for (const name of ["before", "after"]) {
    const a = node("a", r[name].id);
    const arrow = node("i");
    arrow.dataset.lucide = "arrow-up-right";
    a.append(arrow);
    a.href =
      "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/" +
      encodeURIComponent(r[name].id);
    a.target = "_blank";
    a.rel = "noopener";
    p.append(
      a,
      node("p", r[name].datetime.replace("T", " ").slice(0, 19) + " UTC"),
    );
  }
  icons();
  if (r.roi)
    p.append(
      node(
        "p",
        "Region bounds (west, south, east, north) " +
          r.roi.map((v) => v.toFixed(6)).join(", "),
      ),
    );
  p.append(
    node(
      "p",
      "The two dates share a " +
        fmt(Math.sqrt(current.stats.pixel_m2)) +
        " m equal-area grid. The map uses Web Mercator for display. Outside the usable area, the street map shows through.",
    ),
  );
  p.append(node("p", "Saved run · " + current.id));
};
$("history").onclick = () =>
  task(async () => {
    const rows = (await refreshHistory()).results;
    dialog("Saved runs");
    if (!rows.length)
      txt(
        "list",
        "No completed runs yet. Run an analysis to save your first result.",
      );
    for (const r of rows) {
      const btn = node("button"),
        left = node("div", dateLabel(r.before) + " → " + dateLabel(r.after));
      left.append(
        node("small", areaCenter(r) + (r.roi ? " · Region" : " · Full crop")),
        node("small", r.id),
      );
      btn.append(left, node("b", fmt(r.ha) + " ha"));
      btn.onclick = () => {
        box.close();
        task(async () => {
          stage("Opening saved run…");
          await openResult(r.id);
        });
      };
      $("list").append(btn);
    }
  });
function resultMode(visible) {
  document.body.classList.toggle("viewing", visible);
  for (const id of ["complete", "back", "results", "mapControls", "bottom"])
    show(id, visible);
  show("setup", !visible);
  show("chip", !visible);
  $("map").classList.toggle("showing", visible);
}
function thumbnail(img, url) {
  // The API retains the full grid for region layers. Frame the selected part of
  // that projected image so a small rectangle stays visible in the scene list.
  img.style.removeProperty("object-view-box");
  if (selectedBounds && CSS.supports("object-view-box", "inset(1%)")) {
    const project = (ll) => map.project(ll, 18);
    const origin = project(focusBounds.getNorthWest());
    const size = project(focusBounds.getSouthEast()).subtract(origin);
    const start = project(selectedBounds.getNorthWest()).subtract(origin);
    const end = project(selectedBounds.getSouthEast()).subtract(origin);
    const edges = [
      start.y / size.y,
      1 - end.x / size.x,
      1 - end.y / size.y,
      start.x / size.x,
    ];
    img.style.setProperty(
      "object-view-box",
      "inset(" + edges.map((v) => Math.max(0, 100 * v) + "%").join(" ") + ")",
    );
  }
  img.src = url;
}
async function openResult(id) {
  const [result, bounds] = await Promise.all([
    api("results/" + id),
    api("results/" + id + "/bounds"),
  ]);
  current = result;
  const s = current.stats,
    r = s.phase3;
  resultMode(true);
  clearSpot();
  focusBounds = L.latLngBounds(bounds);
  selectedBounds = r.roi ? boxFromArray(r.roi) : null;
  marker.clearLayers();
  draftBox = null;
  stopDrawing();
  divider = 50;
  category = 0;
  const start = dateLabel(r.before.datetime),
    end = dateLabel(r.after.datetime);
  txt("dates", start + " → " + end);
  txt("location", areaCenter(r));
  txt("place", areaCenter(r));
  txt("product", "Sentinel-2 L2A · " + fmt(Math.sqrt(s.pixel_m2)) + " m grid");
  ["before", "after"].forEach((key, i) => {
    const date = i ? end : start,
      item = r[key];
    txt("date" + i, date);
    txt(key + "Tag", (i ? "After" : "Before") + " · " + date);
    txt("source" + i, (i ? "After" : "Before") + " · " + item.id.split("_")[0]);
    thumbnail($("thumb" + i), "/api/results/" + result.id + "/layer/" + key);
  });
  $("tuning").append($("thresholds"));
  $("thresholds").open = false;
  for (const k of limits) $(k).value = s.settings[k];
  updatePreset();
  $("report").href = "./reports/?run=" + result.id;
  renderStats();
  validation();
  showTab(false);
  map.invalidateSize({ animate: false });
  fit();
  setMode("compare");
  for (const section of ["sidebar", "results", "regions", "validation"])
    $(section).scrollTop = 0;
  window.scrollTo(0, 0);
}
async function newAnalysis() {
  if (drawing) stopDrawing();
  current = null;
  draftBox = null;
  selectedBounds = null;
  layers.clearLayers();
  areas.clearLayers();
  clearSpot();
  beforeLayer = null;
  changeLayer = null;
  resultMode(false);
  for (const id of ["overlayKey", "swipe", "quickDraw", "draft"])
    show(id, false);
  $("settings").prepend($("thresholds"));
  $("thresholds").open = false;
  for (const k of limits) $(k).value = $(k).defaultValue;
  $("lat").value = $("lon").value = "";
  txt("location", "Change explorer");
  txt("dates", "Sentinel-2 L2A");
  await setSource("map");
  $("sidebar").scrollTop = 0;
  window.scrollTo(0, 0);
}
$("back").onclick = $("replace").onclick = () => task(newAnalysis);
let focusSensitivity = false;
task(async () => {
  const data = await refreshHistory();
  const pending = sessionStorage.getItem("pending");
  if (pending) await poll(pending);
  else if (data.results.length) {
    stage("Opening your latest analysis…");
    const query = new URL(location.href);
    const requested = query.searchParams.get("run");
    const match = data.results.find((r) => r.id === requested);
    await openResult((match || data.results[0]).id);
    focusSensitivity = Boolean(match && query.hash === "#sensitivity");
    if (match && query.hash === "#validation") {
      showTab(true);
      $("bottom").scrollIntoView({ block: "nearest" });
    }
    if (requested) window.history.replaceState(null, "", location.pathname);
  }
}).then(() => {
  // The loading task enables the slider only after the saved run is ready.
  if (focusSensitivity) {
    $("sensitivity").focus();
    $("sensitivity").scrollIntoView({ block: "center" });
  }
});
