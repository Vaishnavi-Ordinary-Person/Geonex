"use strict";
const $ = (id) => document.getElementById(id);
const put = (id, text) => {
  $(id).textContent = text;
};
const el = (kind, txt) => {
  const x = document.createElement(kind);
  if (txt !== undefined) x.textContent = txt;
  return x;
};
const fmt = (n, places = 2) =>
  n == null
    ? "N/A"
    : n.toLocaleString("en-US", { maximumFractionDigits: places });
const pct = (n) => (n == null ? "N/A" : fmt(n * 100, 3) + "%");
const urlParams = new URLSearchParams(location.search);
const issue = (text) => {
  put("error", text);
  $("error").hidden = false;
};
async function read(url) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check your saved run and the Phase 9 server.",
    );
  }
  return response;
}
function categoryRow(item, container) {
  const row = el("div"),
    dot = el("i");
  dot.style.background = item.color;
  row.append(
    dot,
    el("span", item.category),
    el("b", fmt(item.hectares) + " ha"),
  );
  $(container).append(row);
}
async function openReport() {
  lucide.createIcons();
  const list = (await (await read("/api/history")).json()).results;
  if (!list.length) {
    put(
      "loading",
      "No completed analyses yet. Open Dashboard and compare two scenes to create your first report.",
    );
    return;
  }
  for (const r of list)
    $("runs").add(
      new Option(
        r.before +
          " → " +
          r.after +
          " · " +
          r.id.slice(-6) +
          (r.roi ? " · Region" : ""),
        r.id,
      ),
    );
  const run = urlParams.get("run") || list[0].id;
  $("runs").hidden = false;
  $("runs").onchange = () => location.assign("./?run=" + $("runs").value);
  $("runs").value = run;
  if (!list.some((r) => r.id === run))
    throw Error("Run unavailable. Choose a saved run above.");
  const base = "/api/results/" + run + "/";
  const params = new URLSearchParams();
  for (const key of ["weights", "patch"])
    if (urlParams.has(key)) params.set(key, urlParams.get(key));
  const query = params.toString() ? "?" + params : "";
  $("dashboard").href = "../?run=" + run;
  const d = await (await read(base + "brief" + query)).json();
  document.title = "GeoNex · " + run + " · Satellite change report";
  put(
    "scene",
    "Sentinel-2 L2A   /   " + (d.roi ? "Selected region" : "5 km crop"),
  );
  put("location", d.dates.join(" → ") + "    ·    " + d.position);
  if (d.warning) {
    put("warning", d.warning);
    $("warning").hidden = false;
  }
  put("flag", fmt(d.flagged.hectares) + " ha");
  put("share", pct(d.flagged.pixels / d.valid.pixels) + " of usable area");
  put("usable", pct(d.coverage));
  put("valid", fmt(d.valid.hectares) + " ha analysed");
  put(
    "score",
    d.priority.value == null ? "N/A" : fmt(d.priority.value) + " / 100",
  );
  put(
    "band",
    d.priority.value == null
      ? "No weighted evidence"
      : d.priority.band +
          " priority" +
          (d.priority.renormalized ? " · Adjusted weights" : ""),
  );
  put(
    "labels",
    d.validation ? fmt(d.validation.samples) + " pixels" : "Unavailable",
  );
  put(
    "accuracy",
    d.validation
      ? "Sample accuracy " + pct(d.validation.accuracy)
      : "Accuracy unavailable",
  );
  for (const [key, id, fmt] of [
    ["before", "before", "before"],
    ["after", "after", "after"],
    ["change", "change_map", "png"],
  ]) {
    if (d.pdf_issue?.includes(id + ".png")) {
      $(key).hidden = true;
      continue;
    }
    $(key).onerror = () =>
      issue(
        "Could not load saved imagery. Check the run files and reanalyse the pair.",
      );
    $(key).src = base + "export/" + fmt;
  }
  put("early", "Before · " + d.dates[0]);
  put("late", "After · " + d.dates[1]);
  put(
    "grid",
    fmt(Math.sqrt(d.pixel_m2)) + " m grid · Dark blue shows excluded cells",
  );
  $("png").href = base + "export/png";
  if (d.pdf_issue?.includes("change_map.png")) {
    $("changes").disabled = true;
    $("png").hidden = true;
  }
  for (const id of ["pair", "changes"])
    $(id).onclick = () => {
      $("pictures").hidden = id !== "pair";
      $("map").hidden = id === "pair";
      for (const other of ["pair", "changes"])
        $(other).setAttribute("aria-pressed", String(id === other));
    };
  put("summary", d.summary);
  const cats = d.categories.slice(1).sort((a, b) => b.pixels - a.pixels);
  for (const row of cats) {
    categoryRow(row, "legend");
    if (!row.pixels) continue;
    const piece = el("div");
    piece.style.width = (100 * row.pixels) / d.flagged.pixels + "%";
    piece.style.background = row.color;
    $("bar").append(piece);
    categoryRow(row, "areas");
  }
  if (!d.flagged.pixels) $("bar").hidden = true;
  if (d.focus) {
    put(
      "focusTitle",
      d.focus.patch === d.largest.patch
        ? "Largest hotspot"
        : "Selected hotspot",
    );
    put(
      "patch",
      d.focus.category +
        " · " +
        fmt(d.focus.hectares) +
        " ha · " +
        fmt(d.focus.pixels, 0) +
        " pixels",
    );
  } else put("patch", "No hotspots detected");
  put("signal", d.evidence);
  put("check", d.check);
  const explore = new URLSearchParams(params);
  explore.set("run", d.id);
  if (d.focus) {
    explore.set("patch", d.focus.patch);
    if (d.focus.pixels < 16) explore.set("minimum", "1");
  }
  $("inspect").href = "../impact/?" + explore;
  $("validation").href = "../validate/?run=" + d.id;
  $("original").href = base + "report";
  $("facts").href = base + "brief" + query;
  $("facts").download = d.id + "_brief.json";
  for (const [q, answer] of d.answers) {
    const block = el("details");
    block.name = "question";
    block.append(el("summary", q), el("p", answer));
    $("questions").append(block);
  }
  if (d.pdf_issue) {
    $("pdf").disabled = true;
    issue("PDF unavailable. " + d.pdf_issue);
  }
  $("pdf").onclick = async () => {
    $("pdf").disabled = true;
    put("downloadText", "Preparing report…");
    $("error").hidden = true;
    try {
      const response = await read(base + "export/pdf" + query);
      if (
        !(response.headers.get("content-type") || "").startsWith(
          "application/pdf",
        )
      )
        throw Error("PDF unavailable. Restart the Phase 9 launcher.");
      const file = await response.blob();
      const uri = URL.createObjectURL(file);
      const a = el("a");
      a.href = uri;
      a.download =
        "GeoNex_" +
        run +
        (params.has("patch") ? "_patch" + params.get("patch") : "") +
        ".pdf";
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(uri), 5000);
    } catch (e) {
      issue(e.message);
    } finally {
      $("pdf").disabled = false;
      put("downloadText", "Download PDF");
    }
  };
  $("loading").hidden = true;
  $("view").hidden = false;
}
openReport().catch((e) =>
  put("loading", e.message + " Open Dashboard to review the saved analysis."),
);
