"use strict";
const $ = (id) => document.getElementById(id);
const set = (id, s) => ($(id).textContent = s);
const show = (id, on) => ($(id).hidden = !on);
const f = (v, n = 2) =>
  v == null ? "N/A" : v.toLocaleString("en-US", { maximumFractionDigits: n });
const pct = (v) => (v == null ? "N/A" : f(v * 100, 3) + "%");
const signed = (v) => (v == null ? "N/A" : (v > 0 ? "+" : "") + f(v, 4));
const date = (x) =>
  new Date(x.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
const pos = (lat, lon) => lat.toFixed(5) + "°, " + lon.toFixed(5) + "°";
const icons = () => lucide.createIcons();
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function link(label, href, download = false) {
  const a = el("a", label);
  a.href = href;
  if (download) a.download = typeof download === "string" ? download : "";
  return a;
}
let timer;
function error(s) {
  set("error", s);
  show("error", !!s);
  clearTimeout(timer);
  timer = setTimeout(() => show("error", false), 7000);
}
async function get(url) {
  const res = await fetch(url);
  if (!res.ok) {
    const value = await res.json().catch(() => ({}));
    if (res.status === 404)
      throw Error(
        "Impact API unavailable. Restart with the updated Start-GeoNex.cmd and check the saved run.",
      );
    throw Error(
      typeof value.detail === "string"
        ? value.detail
        : "Check the selected analysis or settings.",
    );
  }
  return res.json();
}
const query = new URLSearchParams(location.search);
const defaults = [35, 25, 20, 20];
let run,
  data,
  extent,
  map,
  photo,
  visible = true,
  selection = null,
  rows = [],
  geo,
  focus = null,
  side = "after",
  version = 0,
  filter = "";
let features = new Map(),
  buttons = new Map();
const url = (s) => "/api/results/" + run + "/" + s;
const scoreUrl = (weights) => url("impact?weights=" + weights.join(","));
const box = $("dialog"),
  content = $("content");
function modal(title) {
  set("title", title);
  content.replaceChildren();
  if (!box.open) box.showModal();
  box.scrollTop = 0;
}
$("close").onclick = () => box.close();
function note(s, cls) {
  content.append(el("p", s, cls));
}
function table(head, records) {
  const wrap = el("div", undefined, "scroll"),
    grid = el("table");
  const header = grid.createTHead().insertRow(),
    body = grid.createTBody();
  for (const item of head) header.append(el("th", item));
  for (const record of records) {
    const tr = body.insertRow();
    for (const item of record) {
      const cell = tr.insertCell();
      if (item instanceof HTMLElement) cell.append(item);
      else cell.textContent = item;
    }
  }
  wrap.append(grid);
  content.append(wrap);
}
function renderSummary() {
  const s = data.priority;
  set("score", f(s.value));
  set("band", s.band);
  $("band").dataset.band = s.band;
  set(
    "weightHint",
    s.value == null
      ? "No weighted evidence · Edit"
      : s.renormalized
        ? "Weights adjusted · Details"
        : "Custom priority · Details",
  );
  set("flagged", f(data.flagged.hectares) + " ha");
  set("flagPct", f(data.flagged.percent_valid, 3) + "% of usable area");
  set("coverage", pct(data.quality.usable));
  $("quality").classList.toggle("poor", data.quality.usable < 0.5);
  set(
    "coverageText",
    data.quality.usable < 0.5
      ? "Low coverage · Review evidence"
      : "Evidence checks",
  );
  set("study", data.roi ? "Selected region" : "Sentinel-2 L2A · 5 km crop");
  set("dates", date(data.before) + " → " + date(data.after));
  const center = data.roi
    ? {
        lat: (data.roi[1] + data.roi[3]) / 2,
        lon: (data.roi[0] + data.roi[2]) / 2,
      }
    : data.center;
  set(
    "point",
    pos(center.lat, center.lon) + " · " + f(data.valid.hectares) + " ha",
  );
}
function scoreDetails() {
  modal("Impact score · " + f(data.priority.value) + " / 100");
  const p = data.priority,
    inputs = [];
  note(
    "This custom score prioritizes areas for review. It covers the whole analysed region, even when the hotspot list is filtered. It cannot establish environmental damage or official risk.",
  );
  const records = p.components.map((c, i) => {
    const input = el("input");
    input.type = "number";
    input.min = 0;
    input.max = 100;
    input.step = "any";
    input.required = true;
    input.value = c.requested;
    input.setAttribute("aria-label", c.name + " weight");
    inputs.push(input);
    const title = el("div", c.name);
    title.append(
      el(
        "small",
        c.basis + " · " + f(c.numerator) + " / " + f(c.denominator) + " px",
      ),
    );
    if (c.reason) title.append(el("small", c.reason, "warn"));
    if (c.support !== data.valid.pixels)
      title.append(el("small", f(c.support) + " usable index differences"));
    return [
      title,
      pct(c.fraction),
      input,
      c.effective == null ? "N/A" : f(c.effective) + "%",
      f(c.points, 3),
    ];
  });
  table(
    ["Component & baseline", "Share", "Weight %", "Applied", "Points"],
    records,
  );
  const bar = el("div", undefined, "row actions"),
    total = el("b"),
    reset = el("button", "Defaults"),
    apply = el("button", "Apply weights", "primary");
  apply.id = "applyWeights";
  reset.id = "defaultWeights";
  function validate() {
    const sum = inputs.reduce((a, x) => a + x.valueAsNumber, 0);
    apply.disabled =
      inputs.some((x) => !x.validity.valid) || Math.abs(sum - 100) > 1e-7;
    total.textContent = (Number.isFinite(sum) ? f(sum, 4) : "—") + "% of 100%";
    total.classList.toggle("warn", apply.disabled);
  }
  inputs.forEach((i) => (i.oninput = validate));
  reset.onclick = () => {
    inputs.forEach((x, i) => (x.value = defaults[i]));
    validate();
  };
  apply.onclick = async () => {
    const weights = inputs.map((x) => x.valueAsNumber);
    apply.disabled = true;
    try {
      data = await get(scoreUrl(weights));
      renderSummary();
      remember();
      if (box.open) scoreDetails();
    } catch (e) {
      note(e.message, "alert");
      validate();
    }
  };
  bar.append(total, reset, apply);
  content.append(bar);
  validate();
  note(
    "Points equal share × applied weight in percent. A missing baseline or missing evidence excludes its term. Remaining weights are rescaled to 100%. If none have weight, the score is unavailable.",
  );
  note(
    "All flagged area includes uncertain and appearance-only signals. Loss and built-up pixels can also contribute to that broad term. Gains alone do not establish damage.",
  );
  note(
    "Bands use the unrounded score. Minimal through 20, Low through 40, Moderate through 60, High through 80 and Critical above 80.",
  );
  if (p.renormalized || p.value === null)
    note(
      p.value == null
        ? "No available component has a positive weight. Choose another weighting."
        : "Adjusted for " +
            p.components
              .filter((c) => c.reason)
              .map((c) => c.name.toLowerCase())
              .join(", ") +
            ".",
      "alert",
    );
}
function qualityDetails() {
  modal("Evidence checks");
  const q = data.quality,
    v = q.validation;
  table(
    ["Check", "What is available"],
    [
      [
        "Acquisitions",
        q.distinct_dates
          ? data.scene_ids.join(" → ")
          : "Distinct dates could not be confirmed.",
      ],
      [
        "Registration",
        "Grid metadata verified. Inspect stable landmarks for residual offsets.",
      ],
      [
        "Cloud and shadow mask",
        q.scene_mask
          ? "SCL screening · " + pct(q.usable) + " usable"
          : "Screening metadata unavailable",
      ],
      [
        "Spectral bands",
        q.bands
          ? "Green, red, near-infrared and shortwave infrared recorded"
          : "Band metadata incomplete",
      ],
      [
        "Reference labels",
        v
          ? f(v.samples) +
            " labeled pixels · " +
            pct(v.coverage) +
            " of valid cells"
          : "No submitted reference labels",
      ],
      [
        "Independent validation",
        v?.declared
          ? "Reviewer declared independent labels. Representativeness is unverified."
          : "No independence declaration on record.",
      ],
      [
        "Same-image control",
        data.same_image == null
          ? "Unavailable"
          : f(data.same_image) + " pixels flagged",
      ],
    ],
  );
  note(
    "Inspect cloud edges, haze, shadows and seasonal differences. Coverage measures how much area was usable. Accuracy requires independent labels.",
  );
  if (q.usable < 0.5)
    note(
      "Less than half of this region passed screening. Choose a clearer acquisition pair before interpreting the score.",
      "alert",
    );
  content.append(
    link("Download alignment check", url("export/alignment"), true),
    link("Review reference labels", "../validate/?run=" + run),
  );
}
function method() {
  modal("How hotspots are ranked");
  note(
    "A hotspot groups touching pixels of one category, including diagonal neighbors. The minimum size filters the saved patches. It cannot restore pixels removed during detection.",
  );
  note(
    "Area + signal ranks patches by hectares × (1 + intensity). The intensity bonus uses the magnitude of the mean signed index change divided by 2, capped at 1. For appearance-only patches it uses mean normalized RGB difference. Conflicting evidence receives no bonus.",
  );
  note(
    "The Area option sorts by pixel count. Neither ranking measures accuracy or environmental harm. The Impact score uses all valid pixels independently of these display settings.",
  );
  note(
    "Each pixel covers " +
      f(data.pixel_m2) +
      " m² on the equal-area analysis grid. Imagery is reprojected for the map. Paired crops show the original grid with some context around the patch.",
  );
}
function remember() {
  const params = new URLSearchParams({
    run,
    weights: data.priority.components.map((c) => c.requested).join(","),
    minimum: $("minimum").value,
    category: $("category").value,
    sort: $("sort").value,
  });
  if (selection) params.set("patch", selection.id);
  window.history.replaceState(null, "", "./?" + params);
}
function initMap(bounds) {
  extent = data.roi
    ? L.latLngBounds([
        [data.roi[1], data.roi[0]],
        [data.roi[3], data.roi[2]],
      ])
    : L.latLngBounds(bounds);
  map = L.map("map", {
    zoomControl: false,
    zoomSnap: 0.1,
    zoomAnimation: false,
    maxZoom: 19,
    preferCanvas: true,
  });
  const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);
  tiles.on("load", () =>
    show("tiles", !document.querySelector(".leaflet-tile-loaded")),
  );
  tiles.on("tileload", () => show("tiles", false));
  L.control.zoom({ position: "topright" }).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);
  const photos = {};
  for (const key of ["before", "after"])
    photos[key] = L.imageOverlay(url("layer/" + key), bounds, {
      interactive: false,
      zIndex: 1,
    }).on("error", () =>
      error("Image unavailable. Check the saved run files."),
    );
  const setSide = (k) => {
    side = k;
    if (photo) map.removeLayer(photo);
    photo = photos[k].addTo(map);
    set(
      "caption",
      date(data[k]) + " · " + f(Math.sqrt(data.pixel_m2)) + " m grid",
    );
    for (const button of document.querySelectorAll("[data-side]"))
      button.setAttribute("aria-pressed", String(button.dataset.side === side));
  };
  for (const button of document.querySelectorAll("[data-side]"))
    button.onclick = () => setSide(button.dataset.side);
  setSide("after");
  $("fit").onclick = fit;
  $("overlay").onclick = () => toggle(!visible);
  fit();
  new ResizeObserver(() => {
    map.invalidateSize({ pan: false });
    if (focus) zoom();
    else fit();
  }).observe($("map"));
}
function toggle(value) {
  visible = value;
  $("overlay").setAttribute("aria-pressed", String(visible));
  if (!geo) return;
  if (visible) geo.addTo(map);
  else geo.remove();
}
function fit() {
  focus = null;
  map.fitBounds(extent, {
    paddingTopLeft: [12, 56],
    paddingBottomRight: [12, 47],
    maxZoom: 19,
    animate: false,
  });
}
function zoom() {
  if (!selection) return;
  focus = selection.id;
  const b = features.get(focus).getBounds();
  map.fitBounds(b.pad(0.23), {
    padding: [43, 64],
    maxZoom: 18,
    animate: false,
  });
}
function style(feature, active = false) {
  const p = feature.properties;
  return {
    color: active ? "#ffffff" : p.color,
    weight: active ? 2.6 : 1.5,
    fillColor: p.color,
    fillOpacity: active ? 0.47 : 0.22,
    opacity: 1,
  };
}
function choose(feature, shouldZoom = false, panels = false) {
  if (selection) {
    const old = features.get(selection.id);
    if (old) old.setStyle(style(selection));
    buttons.get(selection.id)?.setAttribute("aria-pressed", "false");
  }
  selection = feature;
  show("empty", !feature);
  show("inspect", !!feature);
  if (!feature) {
    remember();
    return;
  }
  const layer = features.get(feature.id);
  layer.setStyle(style(feature, true));
  layer.bringToFront();
  const b = buttons.get(feature.id);
  b.setAttribute("aria-pressed", "true");
  const list = $("list");
  if (
    b.offsetTop < list.scrollTop ||
    b.offsetTop + b.offsetHeight > list.scrollTop + list.clientHeight
  )
    list.scrollTop = b.offsetTop - list.clientHeight / 2 + b.offsetHeight / 2;
  inspect(feature);
  if (shouldZoom) {
    toggle(true);
    zoom();
  }
  if (panels && matchMedia("(max-width:850px)").matches)
    $("mapShell").scrollIntoView({ block: "start" });
  remember();
}
function paint(requested) {
  if (geo) geo.remove();
  features.clear();
  buttons.clear();
  selection = null;
  const sort = $("sort").value;
  rows.sort((a, b) => b.properties[sort] - a.properties[sort] || a.id - b.id);
  const n = rows.length,
    area = rows.reduce((a, r) => a + r.properties.hectares, 0);
  set("count", f(n));
  set(
    "selection",
    f(area) + " ha shown · " + f(n) + " of " + f(data.patches) + " patches",
  );
  const list = $("list");
  list.replaceChildren();
  list.scrollTop = 0;
  const group = L.geoJSON(null, {
    style: (f) => style(f),
    onEachFeature: (feature, layer) => {
      const p = feature.properties;
      layer.bindTooltip(p.category + " · " + f(p.hectares) + " ha", {
        sticky: true,
      });
      layer.on("click", () => choose(feature, true));
      features.set(feature.id, layer);
    },
  });
  const frag = document.createDocumentFragment();
  rows.forEach((item, i) => {
    const p = item.properties;
    const button = el("button", undefined, "patch");
    const number = el("span", String(i + 1).padStart(2, "0"), "number");
    const label = el("div", p.category);
    label.append(el("small", signal(p)));
    const dot = el("i", undefined, "dot");
    dot.style.background = p.color;
    button.append(number, dot, label, el("b", f(p.hectares) + " ha"));
    button.setAttribute("aria-pressed", "false");
    button.onclick = () => choose(item, true, true);
    buttons.set(item.id, button);
    frag.append(button);
  });
  list.append(frag);
  geo = group.addData({ type: "FeatureCollection", features: rows });
  toggle(visible);
  if (!n) {
    const msg = data.patches
      ? "Try a smaller minimum or another category. The score still covers the full region."
      : "No changed pixels passed the detector for this analysis.";
    list.append(el("p", msg));
    set("emptyInfo", msg);
    show("all", data.patches > 0);
  }
  fit();
  const target = rows.find((r) => r.id === requested);
  choose(target || rows[0] || null, !!target);
}
async function filterPatches(requested) {
  const min = $("minimum"),
    category = $("category");
  if (!min.checkValidity()) {
    min.reportValidity();
    return;
  }
  const next = "minimum=" + min.value + "&category=" + category.value;
  const request = ++version;
  $("downloads").disabled = true;
  $("list").inert = true;
  try {
    const collection = await get(url("hotspots?" + next));
    if (request !== version) return;
    filter = next;
    rows = collection.features;
    paint(requested);
  } catch (e) {
    if (request === version) {
      error(e.message);
      if (filter) {
        const last = new URLSearchParams(filter);
        min.value = last.get("minimum");
        category.value = last.get("category");
      }
    }
  } finally {
    if (request === version) {
      $("downloads").disabled = false;
      $("list").inert = false;
    }
  }
}
function signal(p) {
  return p.code === 7
    ? "Conflicting signals"
    : p.code === 6
      ? "RGB difference " + f(p.signal, 3)
      : "Δ" + p.indicator + " " + signed(p.signal);
}
function cropURL(p, side) {
  return url("impact/crop/" + p.patch + "/" + side + ".png");
}
function evidence(p) {
  const s = data.settings;
  const other = p.pixels - p.water_conflicts;
  switch (p.code) {
    case 1:
    case 2:
      return [
        "MNDWI crossed zero " +
          (p.code === 1 ? "downward" : "upward") +
          " with support from NDWI or the scene classification mask.",
        "Seasonal water levels, dark surfaces and shoreline shadows can mimic a change.",
      ];
    case 3:
    case 4:
      return [
        (p.code === 3 ? "Before" : "After") +
          " NDVI was above 0.30 and the change passed the " +
          (p.code === 3 ? "loss" : "gain") +
          " threshold.",
        "Check crop cycles, rainfall and haze. An NDVI change alone cannot establish forest cover change.",
      ];
    case 5:
      return [
        "NDBI rose above the change threshold. The later NDBI was positive and NDVI was below 0.30.",
        "Bare soil and bright roofs can look alike. Verify construction independently.",
      ];
    case 6:
      return [
        "RGB difference exceeded " +
          f(s.rgb, 4) +
          " and local structural similarity was below " +
          f(s.ssim, 4) +
          ".",
        "Lighting, haze and small alignment errors can change appearance without a land-cover transition.",
      ];
    case 7:
      return [
        [
          p.water_conflicts
            ? f(p.water_conflicts) +
              " pixels lacked consistent water-transition evidence."
            : "",
          other
            ? f(other) + " pixels had conflicting land or water indicators."
            : "",
        ]
          .join(" ")
          .trim(),
        "The signals disagree. Review individual pixels before assigning a land-cover change.",
      ];
  }
}
function inspect(feature) {
  const p = feature.properties;
  set("rank", "Hotspot " + String(rows.indexOf(feature) + 1).padStart(2, "0"));
  set("name", p.category);
  $("name").style.setProperty("--dot", p.color);
  set("area", f(p.hectares) + " ha · " + f(p.pixels) + " pixels");
  set("coordinates", pos(p.latitude, p.longitude));
  ["before", "after"].forEach((s, i) => {
    const img = $("crop" + i);
    img.onerror = () => error("Could not load the original image crop.");
    img.src = cropURL(p, s);
    set("date" + i, date(data[s]));
  });
  const cells = $("metrics");
  cells.replaceChildren();
  let values;
  if (p.code === 7)
    values = [
      ["Mean ΔNDVI", signed(p.delta_ndvi)],
      ["Mean ΔMNDWI", signed(p.delta_mndwi)],
      ["Mean ΔNDBI", signed(p.delta_ndbi)],
    ];
  else if (p.code === 6)
    values = [
      ["Mean RGB difference", f(p.mean_rgb, 4)],
      ["Mean SSIM", f(p.mean_ssim, 4)],
      ["SSIM limit", "< " + f(data.settings.ssim, 4)],
    ];
  else
    values = [
      [
        p.indicator + " before → after",
        f(p.mean_before, 3) + " → " + f(p.mean_after, 3),
      ],
      ["Mean Δ" + p.indicator, signed(p.signal)],
      ["Pixel threshold", (p.cutoff < 0 ? "< " : "> ") + signed(p.cutoff)],
    ];
  for (const [name, val] of values) {
    const row = el("div");
    row.append(el("span", name), el("b", val));
    cells.append(row);
  }
  const [why, caution] = evidence(p);
  set("why", why);
  set("warning", caution);
  $("inspect").parentElement.scrollTop = 0;
}
function more() {
  const p = selection.properties,
    s = data.settings;
  modal(p.category + " · " + f(p.hectares) + " ha");
  note(
    "Patch centroid " +
      pos(p.latitude, p.longitude) +
      ". The paired crops include nearby pixels. The means below use only cells in this patch.",
  );
  table(
    ["Measurement", "Patch mean", "Configured rule"],
    [
      [
        "ΔNDVI",
        signed(p.delta_ndvi),
        "below −" + f(s.ndvi, 4) + " or above " + f(s.ndvi, 4),
      ],
      [
        "ΔMNDWI",
        signed(p.delta_mndwi),
        "cross zero and |Δ| > " + f(s.mndwi, 4),
      ],
      ["ΔNDBI", signed(p.delta_ndbi), "> " + f(s.ndbi, 4)],
      ["RGB difference", f(p.mean_rgb, 4), "> " + f(s.rgb, 4)],
      ["SSIM", f(p.mean_ssim, 4), "< " + f(s.ssim, 4)],
    ],
  );
  note(
    "Deltas use the later value minus the earlier one. The detector tests each pixel separately. Missing values are excluded from means. The minimum retained patch size in detection was " +
      s.min_pixels +
      " pixels.",
  );
  note(
    "Ranking value " +
      f(p.rank_value, 4) +
      " · " +
      (p.intensity === null
        ? "area only"
        : pct(p.intensity) + " intensity bonus") +
      ".",
  );
  for (const side of ["before", "after"])
    content.append(
      link(
        "Download " + side + " crop",
        cropURL(p, side),
        run + "_" + p.patch + "_" + side + ".png",
      ),
    );
}
function saveJSON() {
  const blob = new Blob(
    [
      JSON.stringify(
        {
          ...data,
          selection: {
            minimum: +$("minimum").value,
            category: +$("category").value,
            sort: $("sort").value,
            shown: rows.length,
            selected_patch: selection?.properties || null,
          },
        },
        null,
        2,
      ),
    ],
    { type: "application/json" },
  );
  const a = link("Export", URL.createObjectURL(blob), run + "_impact.json");
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
function exportsDialog() {
  modal("Export analysis");
  const reportParams = new URLSearchParams({
    weights: data.priority.components.map((c) => c.requested).join(","),
  });
  if (selection) reportParams.set("patch", selection.id);
  content.append(
    link(
      "Read report and answers",
      "../reports/?run=" + run + "&" + reportParams,
    ),
  );
  const pdf = link(
    "Checking PDF files…",
    url("export/pdf?" + reportParams),
    true,
  );
  pdf.hidden = true;
  const pdfStatus = el("p", "Checking PDF files…");
  content.append(pdfStatus, pdf);
  get(url("brief?" + reportParams))
    .then((info) => {
      if (info.pdf_issue)
        pdfStatus.textContent = "PDF unavailable. " + info.pdf_issue;
      else {
        pdfStatus.remove();
        pdf.textContent = "Environmental report · PDF";
        pdf.hidden = false;
      }
    })
    .catch((e) => {
      pdfStatus.textContent = "PDF unavailable. " + e.message;
    });
  note(
    "The PDF and JSON use the entire region and current weights. The PDF highlights the selected patch or, if none is selected, the largest patch. GeoJSON and CSV contain the " +
      f(rows.length) +
      " patches matching the active filters, ordered by area plus signal.",
  );
  const jsonButton = el("button", "Impact summary · JSON");
  jsonButton.onclick = saveJSON;
  content.append(
    jsonButton,
    link(
      "Hotspot boundaries · GeoJSON",
      url("impact/export/geojson?" + filter),
      true,
    ),
    link(
      "Hotspot measurements · CSV",
      url("impact/export/csv?" + filter),
      true,
    ),
    link("Detection mask · GeoTIFF", url("export/tif"), true),
  );
  note(
    "GeoJSON uses WGS84 longitude and latitude. Areas are measured on the equal-area source grid. Empty filters produce an empty feature collection and a CSV header.",
  );
}
async function start() {
  icons();
  const history = await get("/api/history");
  if (!history.results.length) {
    set(
      "loading",
      "No completed analyses yet. Open the dashboard and run a comparison first.",
    );
    return;
  }
  for (const r of history.results)
    $("runs").add(
      new Option(
        date(r.before) +
          " → " +
          date(r.after) +
          (r.roi ? " · Region" : "") +
          " · " +
          r.id.slice(-6),
        r.id,
      ),
    );
  run = query.get("run") || history.results[0].id;
  if (!history.results.some((r) => r.id === run))
    throw Error("Choose an available saved run from the dashboard.");
  $("runs").value = run;
  show("runs", true);
  $("runs").onchange = () => location.assign("./?run=" + $("runs").value);
  $("dashboard").href = "../?run=" + run;
  const weights = (query.get("weights") || defaults.join(","))
    .split(",")
    .map(Number);
  const [summary, bounds] = await Promise.all([
    get(scoreUrl(weights)),
    get(url("bounds")),
  ]);
  data = summary;
  set("loading", "Loading the map…");
  show("loading", false);
  show("app", true);
  renderSummary();
  $("category").add(new Option("All categories", "0"));
  for (const c of data.categories.slice(1))
    $("category").add(new Option(c.category, c.code));
  if (/^[0-7]$/.test(query.get("category")))
    $("category").value = query.get("category");
  if (
    Number.isInteger(+query.get("minimum")) &&
    +query.get("minimum") > 0 &&
    +query.get("minimum") <= 4000000
  )
    $("minimum").value = query.get("minimum");
  if (query.get("sort") === "pixels") $("sort").value = "pixels";
  initMap(bounds);
  $("priority").onclick = scoreDetails;
  $("quality").onclick = qualityDetails;
  $("method").onclick = method;
  $("more").onclick = more;
  $("zoom").onclick = () => {
    toggle(true);
    zoom();
    $("mapShell").scrollIntoView({ block: "nearest" });
  };
  $("downloads").onclick = exportsDialog;
  $("category").onchange = $("minimum").onchange = () => filterPatches();
  $("minimum").onkeydown = (e) => {
    if (e.key === "Enter") $("minimum").blur();
  };
  $("sort").onchange = () => paint(null);
  $("all").onclick = () => {
    $("minimum").value = "1";
    $("category").value = "0";
    filterPatches();
  };
  $("tune").onclick = () => location.assign("../?run=" + run + "#sensitivity");
  await filterPatches(Number(query.get("patch")));
}
start().catch((e) => {
  show("app", false);
  show("loading", true);
  set("loading", e.message + " Check the server and open a saved analysis.");
});
