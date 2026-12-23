"use strict";
const $ = (id) => document.getElementById(id);
const fmt = (x, n = 2) =>
  x.toLocaleString("en-US", { maximumFractionDigits: n });
const percent = (x) => (x == null ? "N/A" : fmt(x * 100, 3) + "%");
const date = (d) =>
  new Date(d.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-GB", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    year: "numeric",
  });
function node(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
const show = (id, state) => ($(id).hidden = !state);
function set(id, value) {
  $(id).textContent = value;
}
const EMPTY = 255,
  SIZE = 800;
const colors = ["#20dfb4", "#ff805f"];
const canvases = [$("before"), $("after")];
let run,
  grid,
  valid,
  images,
  labels,
  eligible,
  base,
  view,
  target = null,
  randomPoint = null;
let tool = "stable",
  marks = true,
  origin = "manual",
  work = false,
  key,
  storageOK = true;
let undo = [],
  redo = [],
  records = [],
  timer,
  drag = null;
const path = (s) => "/api/results/" + run + "/" + s;
function notify(message) {
  clearTimeout(timer);
  set("notice", message);
  show("notice", true);
  timer = setTimeout(() => show("notice", false), 5500);
}
function decode(data) {
  return Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
}
function encode(array) {
  let str = "";
  for (let i = 0; i < array.length; i += 8192)
    str += String.fromCharCode(...array.subarray(i, i + 8192));
  return btoa(str);
}
async function request(url, settings = {}) {
  const response = await fetch(url, { cache: "no-store", ...settings });
  if (!response.ok) {
    const info = await response.json().catch(() => ({}));
    if (response.status === 404)
      throw Error(
        "Review service unavailable. Restart the Phase 7 server and reopen a saved run.",
      );
    throw Error(
      typeof info.detail === "string"
        ? info.detail
        : "Check the reference and try again.",
    );
  }
  return response;
}
const get = async (url) => (await request(url)).json();
async function submit(s, data) {
  return request(path(s), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}
function exportFile(blob, name) {
  const a = node("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
function imageFor(side) {
  const img = new Image();
  img.src = path("export/" + side);
  return img.decode().then(() => img);
}
function pack() {
  return { schema_name: $("schema").value, data: encode(labels) };
}
function persist() {
  try {
    localStorage.setItem(
      key,
      JSON.stringify({ ...pack(), source: origin, note: $("note").value }),
    );
    storageOK = true;
  } catch {
    storageOK = false;
  }
}
function restore() {
  try {
    const saved = JSON.parse(localStorage.getItem(key));
    if (!saved) return;
    const data = decode(saved.data);
    if (
      data.length !== valid.length ||
      !["binary", "categories"].includes(saved.schema_name)
    )
      return;
    const last = saved.schema_name === "binary" ? 1 : grid.classes.length - 1;
    if (data.some((v, i) => v !== EMPTY && (!valid[i] || v > last))) return;
    labels = data;
    $("schema").value = saved.schema_name;
    $("note").value = saved.note || "";
    origin = saved.source || "manual";
  } catch {
    storageOK = false;
  }
}
function stats() {
  let stable = 0,
    changed = 0;
  for (const n of labels) {
    if (n === 0) stable++;
    else if (n !== EMPTY) changed++;
  }
  return { stable, changed, total: stable + changed };
}
function summary() {
  const { stable, changed, total } = stats();
  set("total", fmt(total) + " pixels");
  set("nStable", fmt(stable));
  set("nChanged", fmt(changed));
  set("pct", percent(total / eligible.length) + " labeled");
  $("stableBar").style.width = (100 * stable) / (total || 1) + "%";
  $("changedBar").style.width = (100 * changed) / (total || 1) + "%";
  set("draft", !storageOK ? "Tab only" : total ? "Draft saved locally" : "");
  set(
    "help",
    !total
      ? "No labels yet. Start with a random usable pixel."
      : !stable || !changed
        ? "One class is missing. Some scores may be unavailable."
        : "Only your labeled, usable pixels count. The sample may be biased.",
  );
  $("undo").disabled = work || !undo.length;
  $("redo").disabled = work || !redo.length;
  $("saveMask").disabled = $("clear").disabled = work || !total;
  $("score").disabled = work || !total || !$("declare").checked;
  $("random").disabled = work || total === eligible.length;
  $("schema").disabled = work || !!total;
  show("classBox", $("schema").value === "categories");
  show("quick", randomPoint !== null);
}
function lock(state) {
  work = state;
  $("app").inert = state;
  $("file").disabled = state || !$("aligned").checked;
  summary();
}
function setTool(name) {
  tool = name;
  for (const el of document.querySelectorAll("[data-tool]"))
    el.setAttribute("aria-pressed", String(el.dataset.tool === tool));
  canvases.forEach(
    (c) => (c.style.cursor = name === "pan" ? "grab" : "crosshair"),
  );
}
function changedCode() {
  return $("schema").value === "categories" ? Number($("category").value) : 1;
}
function labelName(v) {
  return v === EMPTY
    ? "Unmarked"
    : v === 0
      ? "Stable"
      : $("schema").value === "categories"
        ? grid.classes[v]
        : "Changed";
}
function changed() {
  $("declare").checked = false;
  persist();
  summary();
  redraw();
}
function stamp(i, value) {
  if (work || i === null) return;
  if (!valid[i]) return notify("This pixel is outside the usable area.");
  const before = labels[i];
  if (before === value) return;
  undo.push({ i, before, after: value, origin });
  redo = [];
  if (origin === "upload") origin = "mixed";
  labels[i] = value;
  if (i === randomPoint) randomPoint = null;
  target = i;
  if (!marks) toggleMarks();
  changed();
}
function travel(back) {
  const src = back ? undo : redo;
  if (!src.length || work) return;
  const action = src.pop();
  (back ? redo : undo).push(action);
  labels[action.i] = back ? action.before : action.after;
  origin = back
    ? action.origin
    : action.origin === "upload"
      ? "mixed"
      : action.origin;
  target = action.i;
  randomPoint = null;
  changed();
}
function clearDraft() {
  if (
    !confirm(
      "Clear all draft labels for this run? Saved submissions will stay available.",
    )
  )
    return;
  labels.fill(EMPTY);
  undo = [];
  redo = [];
  origin = "manual";
  randomPoint = null;
  target = null;
  $("note").value = "";
  changed();
}
function pixel(i) {
  return { x: (i % grid.width) + 0.5, y: Math.floor(i / grid.width) + 0.5 };
}
function point(event) {
  const r = event.currentTarget.getBoundingClientRect();
  return {
    x: (event.clientX - r.left) / r.width,
    y: (event.clientY - r.top) / r.height,
  };
}
function at(p) {
  const x = Math.floor(view.x + p.x * view.side),
    y = Math.floor(view.y + p.y * view.side);
  return x < 0 || x >= grid.width || y < 0 || y >= grid.height
    ? null
    : y * grid.width + x;
}
function clamp(v, a, b) {
  return Math.max(a, Math.min(b, v));
}
function constrain() {
  for (const [axis, extent] of [
    ["x", grid.width],
    ["y", grid.height],
  ]) {
    const spare = extent - view.side;
    view[axis] = spare < 0 ? spare / 2 : clamp(view[axis], 0, spare);
  }
}
function home() {
  let x0 = grid.width,
    x1 = 0,
    y0 = grid.height,
    y1 = 0;
  for (const i of eligible) {
    const x = i % grid.width,
      y = Math.floor(i / grid.width);
    x0 = Math.min(x0, x);
    x1 = Math.max(x1, x);
    y0 = Math.min(y0, y);
    y1 = Math.max(y1, y);
  }
  const side = Math.min(
    Math.max(grid.width, grid.height),
    Math.max(12, x1 - x0 + 3, y1 - y0 + 3),
  );
  base = { x: (x1 + x0 + 1 - side) / 2, y: (y1 + y0 + 1 - side) / 2, side };
  view = { ...base };
  constrain();
  target = null;
  randomPoint = null;
  summary();
  redraw();
}
function zoom(factor, p = { x: 0.5, y: 0.5 }) {
  const next = clamp(view.side / factor, Math.min(6, base.side), base.side);
  view.x += p.x * (view.side - next);
  view.y += p.y * (view.side - next);
  view.side = next;
  constrain();
  redraw();
}
function chooseRandom() {
  if (work) return;
  const choices = eligible.filter(
    (i) => labels[i] === EMPTY && i !== randomPoint,
  );
  if (!choices.length) return notify("No other unlabeled pixels remain.");
  target = randomPoint = choices[Math.floor(Math.random() * choices.length)];
  const p = pixel(target),
    side = Math.min(38, base.side);
  view = { x: p.x - side / 2, y: p.y - side / 2, side };
  constrain();
  summary();
  redraw();
}
let frame = 0;
function redraw() {
  if (frame) return;
  frame = requestAnimationFrame(() => {
    frame = 0;
    paint();
  });
}
function paint() {
  const scale = SIZE / view.side;
  const coords = (i) => {
    const p = pixel(i);
    return { x: (p.x - view.x) * scale, y: (p.y - view.y) * scale };
  };
  const active = randomPoint ?? target;
  if (active === null) set("cell", "Move over a pixel");
  else
    set(
      "cell",
      "Row " +
        Math.floor(active / grid.width) +
        " · Col " +
        (active % grid.width) +
        " · " +
        (!valid[active] ? "Excluded" : labelName(labels[active])),
    );
  set("zoom", fmt(base.side / view.side, 1) + "×");
  $("minus").disabled = view.side >= base.side;
  $("plus").disabled = view.side <= 6;
  const recorded = [];
  if (marks)
    for (let i = 0; i < labels.length; i++)
      if (labels[i] !== EMPTY) recorded.push(i);
  canvases.forEach((canvas, k) => {
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#070f19";
    ctx.fillRect(0, 0, SIZE, SIZE);
    ctx.drawImage(
      images[k],
      -view.x * scale,
      -view.y * scale,
      grid.width * scale,
      grid.height * scale,
    );
    if (scale >= 30) {
      ctx.beginPath();
      ctx.strokeStyle = "#ffffff2a";
      ctx.lineWidth = 1;
      for (let c = 0; c < view.side + 1; c++) {
        const x = (c - (view.x % 1)) * scale,
          y = (c - (view.y % 1)) * scale;
        ctx.moveTo(x, 0);
        ctx.lineTo(x, SIZE);
        ctx.moveTo(0, y);
        ctx.lineTo(SIZE, y);
      }
      ctx.stroke();
    }
    // Marks represent exactly one grid cell. A larger outline makes isolated marks visible at fit zoom.
    for (const i of recorded) {
      const { x, y } = coords(i);
      if (
        x < 0 - scale ||
        y < 0 - scale ||
        x > SIZE + scale ||
        y > SIZE + scale
      )
        continue;
      ctx.fillStyle = colors[labels[i] === 0 ? 0 : 1];
      ctx.globalAlpha = 0.72;
      ctx.fillRect(x - scale / 2, y - scale / 2, scale, scale);
      if (scale < 9 && recorded.length < 500) {
        ctx.globalAlpha = 1;
        ctx.strokeStyle = ctx.fillStyle;
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.arc(x, y, 6, 0, Math.PI * 2);
        ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;
    if (active !== null) {
      const { x, y } = coords(active),
        r = scale / 2;
      for (const [color, width] of [
        ["#081827", 6],
        [valid[active] ? "#ffffff" : "#ffb753", 2.6],
      ]) {
        ctx.lineWidth = width;
        ctx.strokeStyle = color;
        ctx.beginPath();
        ctx.rect(x - r, y - r, scale, scale);
        for (const [dx, dy] of [
          [1, 0],
          [-1, 0],
          [0, 1],
          [0, -1],
        ]) {
          ctx.moveTo(x + (r + 4) * dx, y + (r + 4) * dy);
          ctx.lineTo(x + (r + 22) * dx, y + (r + 22) * dy);
        }
        ctx.stroke();
      }
    }
  });
}
function toggleMarks() {
  marks = !marks;
  $("visibility").setAttribute("aria-pressed", String(marks));
  $("visibility").querySelector("span").textContent = marks
    ? "Labels"
    : "Hidden";
  redraw();
}
for (const canvas of canvases) {
  canvas.oncontextmenu = (e) => e.preventDefault();
  canvas.addEventListener(
    "wheel",
    (e) => {
      if (!grid || work) return;
      e.preventDefault();
      zoom(e.deltaY > 0 ? 0.8 : 1.25, point(e));
    },
    { passive: false },
  );
  canvas.onpointerdown = (e) => {
    if (work || drag || !e.isPrimary) return;
    canvas.setPointerCapture(e.pointerId);
    drag = {
      id: e.pointerId,
      start: point(e),
      view: { ...view },
      pan: tool === "pan" || e.button !== 0 || e.shiftKey,
    };
    if (!drag.pan) {
      randomPoint = null;
      target = at(drag.start);
      summary();
      redraw();
    }
  };
  canvas.onpointermove = (e) => {
    if (work || !view) return;
    const p = point(e);
    if (drag?.pan && drag.id === e.pointerId) {
      view.x = drag.view.x + (drag.start.x - p.x) * view.side;
      view.y = drag.view.y + (drag.start.y - p.y) * view.side;
      constrain();
    } else if (!drag) target = at(p);
    redraw();
  };
  canvas.onpointerup = (e) => {
    if (!drag || drag.id !== e.pointerId) return;
    const action = drag;
    drag = null;
    if (!action.pan && at(action.start) === at(point(e)))
      stamp(
        at(action.start),
        tool === "stable" ? 0 : tool === "erase" ? EMPTY : changedCode(),
      );
  };
  canvas.onpointercancel = () => {
    drag = null;
  };
  canvas.onpointerleave = () => {
    if (!drag) {
      target = null;
      redraw();
    }
  };
}
function wire() {
  document
    .querySelectorAll("[data-tool]")
    .forEach((b) => (b.onclick = () => setTool(b.dataset.tool)));
  $("plus").onclick = () => zoom(1.5);
  $("minus").onclick = () => zoom(1 / 1.5);
  $("fit").onclick = home;
  $("visibility").onclick = toggleMarks;
  $("random").onclick = $("next").onclick = chooseRandom;
  $("qs").onclick = () => stamp(randomPoint, 0);
  $("qc").onclick = () => stamp(randomPoint, changedCode());
  $("declare").onchange = summary;
  $("schema").onchange = () => {
    undo = [];
    redo = [];
    origin = "manual";
    changed();
  };
  $("category").onchange = () => setTool("change");
  $("undo").onclick = () => travel(true);
  $("redo").onclick = () => travel(false);
  $("clear").onclick = clearDraft;
  $("note").oninput = persist;
  $("saveMask").onclick = async () => {
    lock(true);
    try {
      const response = await submit("review/png", pack());
      exportFile(
        await response.blob(),
        run + "_" + $("schema").value + "_reference.png",
      );
    } catch (e) {
      notify(e.message);
    } finally {
      lock(false);
    }
  };
  $("upload").onclick = openImport;
  $("file").onchange = importFile;
  $("aligned").onchange = () => ($("file").disabled = !$("aligned").checked);
  $("gridInfo").onclick = () => {
    const { valid: omit, ...metadata } = grid;
    exportFile(
      new Blob([JSON.stringify(metadata, null, 2)], {
        type: "application/json",
      }),
      run + "_grid.json",
    );
  };
  $("score").onclick = score;
  $("history").onclick = viewHistory;
  $("versions").onchange = () => renderRecord(records[+$("versions").value]);
  document
    .querySelectorAll(".close")
    .forEach((b) => (b.onclick = () => b.closest("dialog").close()));
  $("run").onchange = () => {
    location.assign("./?run=" + encodeURIComponent($("run").value));
  };
  document.addEventListener("keydown", (e) => {
    if (
      work ||
      e.repeat ||
      document.querySelector("dialog[open]") ||
      ["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)
    )
      return;
    const k = e.key.toLowerCase();
    if (e.metaKey || e.ctrlKey) {
      if (k === "z") {
        e.preventDefault();
        travel(!e.shiftKey);
      }
      return;
    }
    if (k === "n") chooseRandom();
    if (k === "s") stamp(randomPoint ?? target, 0);
    if (k === "c") stamp(randomPoint ?? target, changedCode());
    if (k === "e") stamp(randomPoint ?? target, EMPTY);
    if (k === "escape") {
      target = null;
      randomPoint = null;
      summary();
      redraw();
    }
  });
}

function openImport() {
  const binary = $("schema").value === "binary";
  set(
    "requirements",
    "Select an 8-bit grayscale PNG, " +
      grid.width +
      " × " +
      grid.height +
      " pixels, using " +
      (binary ? "binary labels." : "category codes."),
  );
  const classes = binary ? ["Stable", "Changed"] : grid.classes;
  $("codes").replaceChildren(
    ...classes.map((c, i) => node("div", i + " · " + c)),
    node("div", "255 · Ignore"),
  );
  $("file").value = "";
  $("file").disabled = true;
  $("aligned").checked = false;
  set("importError", "");
  $("importBox").showModal();
}
async function importFile() {
  const file = $("file").files[0];
  if (!file || !$("aligned").checked || work) return;
  $("file").value = "";
  if (file.size > 2000000)
    return set("importError", "Please select a PNG smaller than 2 MB.");
  lock(true);
  $("importBox").inert = true;
  try {
    const response = await request(
      path("review/import?schema_name=" + $("schema").value),
      { method: "POST", headers: { "Content-Type": "image/png" }, body: file },
    );
    const info = await response.json();
    labels = decode(info.data);
    origin = "upload";
    undo = [];
    redo = [];
    target = randomPoint = null;
    $("note").value = "";
    if (!marks) toggleMarks();
    changed();
    home();
    $("importBox").close();
    notify(
      fmt(stats().total) +
        " labels loaded. " +
        fmt(info.dropped) +
        " labels outside the usable area were ignored.",
    );
  } catch (e) {
    set("importError", e.message);
  } finally {
    $("importBox").inert = false;
    lock(false);
  }
}
async function score() {
  if (!stats().total || work || !$("declare").checked) return;
  lock(true);
  try {
    const response = await submit("review/score", {
      ...pack(),
      source: origin,
      independent: true,
      note: $("note").value,
    });
    const v = await response.json();
    // Once scored, never silently carry this reference into a new evaluation.
    labels.fill(EMPTY);
    origin = "manual";
    undo = [];
    redo = [];
    randomPoint = null;
    target = null;
    $("note").value = "";
    $("declare").checked = false;
    try {
      localStorage.removeItem(key);
    } catch {}
    redraw();
    displayScores([v]);
  } catch (e) {
    notify(e.message);
  } finally {
    lock(false);
  }
}
async function viewHistory() {
  if (work) return;
  lock(true);
  try {
    displayScores(await get(path("reviews")));
  } catch (e) {
    notify(e.message);
  } finally {
    lock(false);
  }
}
function displayScores(list) {
  records = list;
  const select = $("versions");
  select.replaceChildren();
  records.forEach((v, i) =>
    select.add(
      new Option(
        (v.created ? new Date(v.created).toLocaleString() : "Earlier review") +
          " · " +
          (v.source || "API") +
          " · " +
          fmt(v.samples) +
          " pixels · " +
          v.reference_id.slice(0, 8),
        i,
      ),
    ),
  );
  show("versions", records.length > 0);
  $("details").replaceChildren();
  set(
    "scoreInfo",
    records.length
      ? date(grid.before) + " → " + date(grid.after) + " · " + run
      : "No saved evaluations for this run. Add independent labels to calculate scores.",
  );
  if (records.length) renderRecord(records[0]);
  $("scores").showModal();
  $("scores").scrollTop = 0;
}
function table(head, rows, style) {
  const wrap = node("div", undefined, "table-wrap"),
    el = node("table", undefined, style);
  const h = el.createTHead().insertRow(),
    body = el.createTBody();
  for (const label of head) h.append(node("th", label));
  for (const row of rows) {
    const tr = body.insertRow();
    row.forEach((value, i) => {
      const td = node(i ? "td" : "th", value);
      if (i === 0) td.scope = "row";
      tr.append(td);
    });
  }
  wrap.append(el);
  return wrap;
}
function renderRecord(v) {
  const details = $("details");
  details.replaceChildren();
  const positive = v.TP + v.FN,
    negative = v.TN + v.FP;
  const summary = node("div", undefined, "sampleNote");
  summary.append(
    node(
      "strong",
      fmt(v.samples) + " usable labels · " + percent(v.coverage) + " coverage",
    ),
    node(
      "div",
      fmt(negative) +
        " stable  ·  " +
        fmt(positive) +
        " changed  ·  " +
        fmt(grid.valid_count - v.samples) +
        " unlabeled usable pixels",
    ),
  );
  details.append(summary);
  const metrics = node("div", undefined, "measures");
  for (const k of ["accuracy", "precision", "recall", "F1", "IoU"]) {
    const item = node("div");
    item.append(node("span", k), node("b", percent(v[k])));
    metrics.append(item);
  }
  details.append(
    metrics,
    node("h3", "Binary confusion matrix"),
    table(
      ["Reference ↓", "Predicted stable", "Predicted change"],
      [
        ["Stable", fmt(v.TN) + " TN", fmt(v.FP) + " FP"],
        ["Changed", fmt(v.FN) + " FN", fmt(v.TP) + " TP"],
      ],
      "matrix",
    ),
    node(
      "p",
      "All flagged categories count as predicted change. N/A means the metric has no defined denominator.",
    ),
  );
  if (!positive || !negative)
    details.append(
      node(
        "p",
        "Only one reference class is present. Accuracy alone can be misleading.",
        "caution",
      ),
    );
  if (v.categories) {
    const extra = node("details");
    extra.append(
      node("summary", "Category agreement · " + percent(v.category_accuracy)),
    );
    extra.append(
      node(
        "p",
        "Each category is compared with all other classes. Support is the number of reference pixels in that category.",
      ),
      table(
        ["Category", "Support", "Accuracy", "Precision", "Recall", "F1", "IoU"],
        v.categories.map((c) => [
          c.code + " · " + c.category,
          fmt(c.support),
          ...["accuracy", "precision", "recall", "F1", "IoU"].map((k) =>
            percent(c[k]),
          ),
        ]),
      ),
      node("h3", "Reference rows × predicted codes"),
      table(
        ["Code", ...v.categories.map((c) => c.code)],
        v.matrix.map((row, i) => [i, ...row]),
      ),
    );
    details.append(extra);
  }
  const provenance = v.independence_declared
    ? "Reviewer declared independent labels. "
    : "Independent labeling was not recorded. ";
  details.append(
    node(
      "p",
      provenance +
        "Representativeness is unverified. Scores apply only to these samples. Never tune thresholds on held-out labels.",
      "caution",
    ),
  );
  if (v.review_note)
    details.append(node("p", "Reference source · " + v.review_note, "note"));
  const files = node("div", undefined, "downloads");
  for (const [kind, text] of [
    ["json", "Metrics JSON"],
    ["csv", "Label coordinates CSV"],
    ["png", "Reference PNG"],
  ]) {
    const a = node("a", text);
    a.href = path("reviews/" + v.reference_id + "/" + kind);
    a.download = "";
    files.append(a);
  }
  details.append(files);
}
async function start() {
  lucide.createIcons();
  const query = new URL(location.href);
  const list = await get("/api/review");
  if (!list.length) {
    set(
      "loading",
      "No completed analyses yet. Use the dashboard to run a comparison first.",
    );
    return;
  }
  const wanted = query.searchParams.get("run");
  if (wanted && !list.some((row) => row.id === wanted))
    throw Error(
      "This saved run is unavailable. Open the dashboard to choose another.",
    );
  run = wanted || list[0].id;
  key = "geonex.review.v1." + run;
  for (const r of list)
    $("run").add(
      new Option(
        r.before +
          " → " +
          r.after +
          (r.roi ? " · region" : "") +
          " · " +
          r.id.slice(-6),
        r.id,
      ),
    );
  $("run").value = run;
  $("back").href = "../?run=" + run + "#validation";
  const [info, before, after] = await Promise.all([
    get(path("review")),
    imageFor("before"),
    imageFor("after"),
  ]);
  grid = info;
  images = [before, after];
  valid = decode(grid.valid);
  if (
    images.some(
      (im) =>
        im.naturalWidth !== grid.width || im.naturalHeight !== grid.height,
    ) ||
    valid.length !== grid.width * grid.height
  )
    throw Error("Image and grid sizes differ. Re-run the analysis.");
  eligible = [];
  for (let i = 0; i < valid.length; i++) if (valid[i]) eligible.push(i);
  if (!eligible.length || eligible.length !== grid.valid_count)
    throw Error("Invalid analysis grid. Try another saved run.");
  labels = new Uint8Array(valid.length).fill(EMPTY);
  set("date1", date(grid.before));
  set("date2", date(grid.after));
  const c = grid.roi
    ? {
        lat: (grid.roi[1] + grid.roi[3]) / 2,
        lon: (grid.roi[0] + grid.roi[2]) / 2,
      }
    : grid.center;
  set(
    "place",
    c.lat.toFixed(4) +
      "°, " +
      c.lon.toFixed(4) +
      "°  ·  " +
      (grid.roi ? "Selected region" : "Full crop") +
      "  ·  " +
      fmt(grid.valid_count) +
      " usable pixels",
  );
  set(
    "grid",
    grid.width +
      " × " +
      grid.height +
      " · " +
      fmt(Math.sqrt(grid.pixel_m2)) +
      " m grid",
  );
  grid.classes.forEach((name, i) => {
    if (i) $("category").add(new Option(i + " · " + name, i));
  });
  restore();
  wire();
  setTool("stable");
  home();
  show("loading", false);
  show("app", true);
  const action = query.hash;
  window.history.replaceState(null, "", "./?run=" + run);
  if (action === "#import") openImport();
  if (action === "#scores") await viewHistory();
}
start().catch((e) =>
  set("loading", e.message + " Check the local server and refresh."),
);
