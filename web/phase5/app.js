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
  photoLayer = null;
const map = L.map("map", {
  zoomControl: false,
  worldCopyJump: true,
  minZoom: 1,
  zoomSnap: 0.25,
}).setView([20, 35], 2);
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
new ResizeObserver(() => {
  map.invalidateSize();
  if (current) fit();
}).observe($("map"));
function error(text) {
  $("error").textContent = text;
  $("error").hidden = !text;
  if (text) $("error").scrollIntoView({ block: "nearest" });
}
function lock(flag) {
  busy = flag;
  $("inputs").disabled = flag;
  $("history").disabled = flag;
  $("back").disabled = flag;
  $("rerun").disabled = flag;
}
function stage(text, progress, description = "") {
  $("progress").hidden = !text;
  $("stage").textContent = text;
  $("progressText").textContent = description;
  if (progress == null) $("bar").removeAttribute("value");
  else $("bar").value = progress;
  if (text) $("progress").scrollIntoView({ block: "nearest" });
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
function selectPoint(lat, lon, zoom) {
  marker.clearLayers();
  const dy = 2.5 / 111.32,
    dx = dy / Math.cos((lat * Math.PI) / 180);
  focusBounds = L.latLngBounds([
    [lat - dy, lon - dx],
    [lat + dy, lon + dx],
  ]);
  L.rectangle(focusBounds, {
    weight: 2,
    color: "#006d5e",
    fillColor: "#33cbbb",
    fillOpacity: 0.12,
  }).addTo(marker);
  L.circleMarker([lat, lon], {
    radius: 6,
    color: "white",
    weight: 2,
    fillOpacity: 1,
    fillColor: "#007468",
  }).addTo(marker);
  $("hint").textContent =
    lat.toFixed(5) + "°, " + lon.toFixed(5) + "° · 5 km square";
  if (zoom) fit();
}
function fit() {
  if (focusBounds)
    map.fitBounds(focusBounds, {
      padding: [20, 26],
      animate: false,
      maxZoom: 16,
    });
  else map.setView([20, 35], 2);
}
$("focus").onclick = fit;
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
map.on("click", (e) => {
  if (busy || current || source !== "map") return;
  const { lat, lng } = e.latlng.wrap();
  if (Math.abs(lat) <= 85) coordinates(lat, lng, false);
});
$("search").oninput = (e) => {
  if (e.target.id === "file") return;
  clearSearch();
  if ($("lat").checkValidity() && $("lon").checkValidity())
    selectPoint(+$("lat").value, +$("lon").value, false);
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
  const q = {
    lat: +$("lat").value,
    lon: +$("lon").value,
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
function pointText(p) {
  return p.lat.toFixed(4) + "°, " + p.lon.toFixed(4) + "°";
}
async function refreshHistory() {
  library = await api("history");
  $("connection").textContent = "Local server online";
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
  selectPoint(pair.center.lat, pair.center.lon, true);
  $("savedInfo").textContent =
    pointText(pair.center) +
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
            pointText(p.center) +
            (p.roi ? " (ROI)" : ""),
          p.id,
        ),
      );
    }
    if (chosen) $("savedPairs").value = chosen;
    selectSaved();
  } else if ($("lat").checkValidity() && $("lon").checkValidity())
    selectPoint(+$("lat").value, +$("lon").value, true);
}
$("fresh").onclick = () => task(() => setSource("map"));
$("local").onclick = () => task(() => setSource("local"));
function options() {
  const o = {};
  for (const name of limits) {
    if (!$(name).checkValidity()) {
      $("settings").querySelector("details").open = true;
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
function selectCategory(i) {
  category = i;
  for (const b of $("categoryList").children)
    b.classList.toggle("active", +b.dataset.id === i);
  setMode("changes");
}
function setMode(value) {
  layerMode = value;
  for (const b of document.querySelectorAll("[data-mode]"))
    b.classList.toggle("active", b.dataset.mode === value);
  $("opacityBox").hidden = value !== "changes";
  const base = "/api/results/" + current.id + "/layer/";
  const real = value === "before" ? "before" : "after";
  const label = current.stats.phase3[real];
  $("hint").textContent =
    value === "changes"
      ? (category
          ? current.stats.categories[category].category
          : "All flagged pixels") +
        " · " +
        dateLabel(label.datetime)
      : dateLabel(label.datetime);
  layers.clearLayers();
  const overlay = (url, opacity, zIndex) => {
    const image = L.imageOverlay(url, focusBounds, {
      opacity,
      zIndex,
      interactive: false,
    });
    image.on("error", () =>
      error("This map layer could not load. You can still open the report."),
    );
    return image.addTo(layers);
  };
  photoLayer = overlay(base + real, 1, 1);
  changeLayer =
    value === "changes"
      ? overlay(
          base + "changes?category=" + category,
          $("opacity").value / 100,
          2,
        )
      : null;
}
for (const b of document.querySelectorAll("[data-mode]"))
  b.onclick = () => setMode(b.dataset.mode);
$("opacity").oninput = () => {
  $("opct").textContent = $("opacity").value + "%";
  if (changeLayer) changeLayer.setOpacity($("opacity").value / 100);
};
$("clearFilter").onclick = () => selectCategory(0);
async function openResult(id) {
  const [result, bounds] = await Promise.all([
    api("results/" + id),
    api("results/" + id + "/bounds"),
  ]);
  current = result;
  const s = result.stats,
    r = s.phase3;
  $("setup").hidden = true;
  $("complete").hidden = false;
  $("mapControls").hidden = false;
  $("map").classList.add("showing");
  marker.clearLayers();
  focusBounds = L.latLngBounds(bounds);
  $("dates").textContent =
    dateLabel(r.before.datetime) + " → " + dateLabel(r.after.datetime);
  $("place").textContent = pointText(r.center) + " · 20 m grid";
  $("area").textContent = fmt(s.changed.hectares) + " ha";
  $("coverage").textContent =
    fmt(s.changed.percent_valid, 3) +
    "% of " +
    fmt(s.valid.hectares) +
    " ha analysed";
  $("categoryList").replaceChildren();
  for (const c of s.categories.slice(1).sort((a, b) => b.pixels - a.pixels)) {
    const b = document.createElement("button"),
      dot = document.createElement("i"),
      area = document.createElement("b");
    dot.style.background = c.color;
    area.textContent = fmt(c.hectares) + " ha";
    b.append(dot, c.category, area);
    b.dataset.id = c.code;
    b.onclick = () => selectCategory(category === c.code ? 0 : c.code);
    $("categoryList").append(b);
  }
  $("report").href = result.report;
  $("caution").textContent =
    fmt(r.valid_fraction * 100) +
    "% usable coverage. " +
    (r.valid_fraction < 0.5 ? "Try a clearer pair. " : "") +
    "Check stable landmarks and shadows before interpreting these candidates.";
  $("sidebar").scrollTop = 0;
  selectCategory(0);
  fit();
  window.scrollTo(0, 0);
}
async function reset(useSaved) {
  const last = current.stats;
  current = null;
  layers.clearLayers();
  $("map").classList.remove("showing");
  $("complete").hidden = true;
  $("mapControls").hidden = true;
  $("setup").hidden = false;
  for (const k of limits)
    $(k).value = useSaved ? last.settings[k] : $(k).defaultValue;
  $("settings").querySelector("details").open = useSaved;
  if (!useSaved) {
    $("lat").value = "";
    $("lon").value = "";
  }
  await setSource(useSaved ? "local" : "map", last.source);
  $("sidebar").scrollTop = 0;
}
$("back").onclick = () => task(() => reset(false));
$("rerun").onclick = () => task(() => reset(true));
$("close").onclick = () => box.close();
function dialog(title) {
  $("list").replaceChildren();
  $("dialogTitle").textContent = title;
  box.showModal();
}
$("history").onclick = () =>
  task(async () => {
    const rows = (await refreshHistory()).results;
    dialog("Saved runs");
    if (!rows.length)
      $("list").textContent =
        "No completed runs yet. Your reports will appear here.";
    for (const r of rows) {
      const b = document.createElement("button"),
        left = document.createElement("div"),
        txt = document.createElement("small");
      left.textContent = r.before + " → " + r.after;
      txt.textContent = pointText(r.center) + " · " + r.id;
      left.append(txt);
      b.append(left, fmt(r.ha) + " ha");
      b.onclick = () => {
        box.close();
        task(() => openResult(r.id));
      };
      $("list").append(b);
    }
  });
$("export").onclick = () => {
  dialog("Export files");
  for (const [key, name] of Object.entries({
    html: "Interactive report",
    csv: "Area table · CSV",
    json: "Statistics · JSON",
    png: "Change map · PNG",
    tif: "Label mask · GeoTIFF",
    alignment: "Alignment check · PNG",
    ndvi: "NDVI · GeoTIFF",
    mndwi: "MNDWI · GeoTIFF",
    ndwi: "NDWI · GeoTIFF",
    ndbi: "NDBI · GeoTIFF",
    evidence: "Detection evidence · GeoTIFF",
  })) {
    const a = document.createElement("a");
    a.href = "/api/results/" + current.id + "/export/" + key;
    a.download = "";
    a.textContent = name;
    const icon = document.createElement("i");
    icon.dataset.lucide = "download";
    a.append(icon);
    $("list").append(a);
  }
  icons();
};
task(async () => {
  try {
    await refreshHistory();
  } catch (e) {
    $("connection").textContent = "Server unavailable";
    throw e;
  }
  const pending = sessionStorage.getItem("pending");
  if (pending) await poll(pending);
});
