"use strict";

// The name we are registered under on the leaderboard, used to find our row in the
// standings and matrix feeds. The visible brand is "Claimscabana" (see index.html);
// this one has to stay the registered name. Do not blanket-rename it.
const TEAM = "Codacabana";
const BUDGET = 60;               // seconds from key release to submission deadline
const REPLAY = 4;                // the clock replays at 4x so nobody waits through it live
const Z90 = 1.2815515655446004;  // standard normal 90th percentile

// SVG presentation attributes cannot read CSS custom properties, so the palette repeats here.
const SANS = "Inter, sans-serif";
const FOREST = "#16463c";
const MINT = "#8adcab";
const MINT_DEEP = "#3f9d6c";
const CLAY = "#c2564a";
const FAINT = "#9b9f9f";
const DIM = "#75797b";

// Both key names work; c2f/llm.py reads whichever the machine already has.
const NO_KEY = "No model key on this machine. Set GEMINI_API_KEY or OPEN_AI_API_KEY in .env.";

const $ = (id) => document.getElementById(id);
const eur = (n) => Math.round(n).toLocaleString("en-US");
const pct = (n) => (100 * n).toFixed(1) + "%";
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

async function live(feed) {
  const r = await fetch(`/api/live/${feed}`);
  if (!r.ok) throw new Error(`${feed} ${r.status}`);
  return r.json();
}

/* ---------------- navigation ---------------- */

const loaders = {};
const loaded = new Set();

document.querySelectorAll(".rail nav button").forEach((btn) => {
  btn.addEventListener("click", () => show(btn.dataset.view));
});

function show(name) {
  // The rail collapses to icons on the engine view; the stylesheet keys off this.
  document.querySelector(".shell").dataset.view = name;
  document.querySelectorAll(".rail nav button").forEach((b) =>
    b.setAttribute("aria-current", String(b.dataset.view === name)));
  document.querySelectorAll(".view").forEach((v) =>
    (v.hidden = v.id !== `view-${name}`));
  if (!loaded.has(name) && loaders[name]) {
    loaded.add(name);
    loaders[name]();
  } else if (name === "engine") {
    // The rail is narrower here, so the graph is wider than when it was last drawn.
    drawWires();
  }
}

/* ---------------- result ---------------- */

function feedState(stale, age) {
  const el = $("feed-state");
  el.innerHTML = stale
    ? `<span class="dot stale"></span>Cached ${Math.round(age)}s ago`
    : `<span class="dot"></span>Live`;
}

loaders.result = async () => {
  let perf, standings, matrix, games;
  try {
    [perf, standings, matrix, games] = await Promise.all([
      live("performance"), live("standings"), live("matrix"), live("games"),
    ]);
  } catch {
    $("feed-state").innerHTML = `<span class="dot stale"></span>Leaderboard unreachable`;
    return;
  }
  feedState(perf.stale, perf.age);

  const p = perf.payload;
  const rows = standings.payload.items || [];
  const us = rows.find((r) => r.team_name === TEAM) || {};
  const done = (games.payload.items || []).filter((g) => g.status === "completed").length;
  $("feed-games").textContent = `${done} cases scored`;

  $("net").textContent = `${eur(p.net)} EUR`;
  $("margin").textContent = `${pct(p.net / p.income)} of everything we invoiced`;
  $("rank-strip").innerHTML = rankStrip(rows, us.rank);
  $("rank").textContent = us.rank ? `${ordinal(us.rank)} of ${rows.length} teams` : "";

  const mine = (matrix.payload.items || []).find((r) => r.team_name === TEAM);
  const cells = mine ? mine.cells : [];
  gameDetail = { cells, ids: matrix.payload.game_ids || [], rivals: matrix.payload.items || [] };
  $("chart-games").innerHTML = gameChart(cells);

  // The only honest delta we have: what the most recent scored case did to the total.
  const last = cells.length ? cells[cells.length - 1] : null;
  const badge = $("last-case");
  badge.textContent = last === null ? "" : `${last >= 0 ? "+" : ""}${eur(last)} last case`;
  badge.className = `pill ${last !== null && last < 0 ? "down" : "up"}`;

  $("money").innerHTML = [
    ["Income", p.income, "in", "\u2197"],
    ["Costs", p.costs, "out", "\u2198"],
  ].map(([label, v, cls, glyph]) => `
    <div class="moneyrow">
      <i class="${cls}">${glyph}</i>
      <div><span>${label}</span><b>${eur(v)} EUR</b></div>
    </div>`).join("");

  // These four outcomes partition every claim we reviewed, so the bar accounts for all of it.
  $("chart-review").innerHTML = stacked(p.reviewed_count, [
    ["Paid, and owed", p.reviewed_accepted_right, "good"],
    ["Refused, and not owed", p.reviewed_correct_rejections, "good alt"],
    ["Paid in error", p.reviewed_accepted_wrong, "bad", "money an insurer never gets back"],
    ["Refused in error", p.reviewed_penalties, "bad alt", "a legitimate invoice, wrongly held up"],
  ]);

  $("chart-issue").innerHTML = stacked(p.issued_count, [
    ["Accepted on sight", p.issued_accepted, "good"],
    ["Challenged", p.issued_count - p.issued_accepted, "good alt",
     "a fair charge is still paid, and the challenger pays a penalty on top"],
  ]);

  const { cases } = await (await fetch("/api/cases")).json();
  $("chart-time").innerHTML = timeChart(
    cases.filter((c) => c.seconds).map((c) => ({ label: c.title, seconds: c.seconds })));
};

/* The field as a row of ticks, tallest where we sit. A place is a position, not a quantity. */
function rankStrip(rows, rank) {
  if (!rank) return "";
  return rows.map((r, i) => {
    const ours = i + 1 === rank;
    return `<span class="tick ${ours ? "ours" : ""}"
      title="${escapeHtml(r.team_name)}: ${eur(r.net)} EUR"></span>`;
  }).join("");
}

function ordinal(n) {
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return `${n}th`;
  return n + ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th");
}

/* Net per game. Positive is money kept, zero or negative is a case that went against us. */
function gameChart(cells) {
  if (!cells.length) return `<p class="msg">No games scored yet.</p>`;
  const W = 900, H = 190, PAD = 26;
  const hi = Math.max(...cells, 0), lo = Math.min(...cells, 0);
  const span = hi - lo || 1;
  const y = (v) => PAD + ((hi - v) / span) * (H - PAD * 2);
  const zero = y(0);
  const slot = (W - 40) / cells.length;
  const bw = Math.max(Math.min(slot * 0.62, 26), 2);

  const bars = cells.map((v, i) => {
    const cx = 20 + slot * (i + 0.5);
    const top = v >= 0 ? y(v) : zero;
    const h = Math.max(Math.abs(y(v) - zero), 1);
    return `<rect x="${(cx - bw / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}"
      height="${h.toFixed(1)}" rx="3" fill="${v > 0 ? FOREST : CLAY}"
      ><title>Game ${i + 1}: ${eur(v)} EUR</title></rect>`;
  }).join("");

  // Label the ends and the best case rather than every bar.
  const best = cells.indexOf(Math.max(...cells));
  const tick = (i, anchor) => `<text x="${20 + slot * (i + 0.5)}" y="${H - 4}" fill="${FAINT}"
    font-family="${SANS}" font-size="10" text-anchor="${anchor}">${i + 1}</text>`;

  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img"
      aria-label="Net result for each of the ${cells.length} games scored so far">
    <line x1="16" y1="${zero}" x2="${W - 16}" y2="${zero}" stroke="${FAINT}"
      stroke-dasharray="3 3" opacity="0.7"/>
    ${bars}
    <text x="16" y="${PAD - 8}" fill="${FAINT}" font-family="${SANS}" font-size="10">
      ${eur(hi)} EUR best case</text>
    <text x="${20 + slot * (best + 0.5)}" y="${y(cells[best]) - 7}" fill="${FOREST}"
      font-family="${SANS}" font-size="10" font-weight="500"
      text-anchor="middle">game ${best + 1}</text>
    ${tick(0, "start")}${cells.length > 1 ? tick(cells.length - 1, "end") : ""}
  </svg>`;
}

/* ---------------- the case by case chart, expanded ---------------- */

// Filled by loaders.result; the expanded view redraws from the same numbers, at full size.
let gameDetail = null;
// matchup is one row per opponent, its cells aligned to the same games. Fetched on first open.
let matchupRows = null;

const compact = (n) => (Math.abs(n) >= 1000 ? `${(n / 1000).toFixed(1)}k` : Math.round(n));

$("games-expand").addEventListener("click", openGames);
$("games-sheet-close").addEventListener("click", closeGames);
$("games-sheet").addEventListener("click", (e) => {
  if (e.target === $("games-sheet")) closeGames();
});
addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("games-sheet").hidden) closeGames();
});

async function openGames() {
  const sheet = $("games-sheet");
  sheet.hidden = false;
  sheet.setAttribute("aria-hidden", "false");
  document.body.classList.add("locked");
  $("games-sheet-close").focus();
  drawGames();

  if (matchupRows === null) {
    // Per-opponent detail is a bonus: the chart and the table stand without it.
    try {
      matchupRows = (await live("matchup")).payload.items || [];
    } catch {
      matchupRows = [];
    }
    if (!sheet.hidden) drawGames();
  }
}

function closeGames() {
  const sheet = $("games-sheet");
  sheet.hidden = true;
  sheet.setAttribute("aria-hidden", "true");
  document.body.classList.remove("locked");
  $("games-expand").focus();
}

function drawGames() {
  const cells = gameDetail ? gameDetail.cells : [];
  if (!cells.length) {
    $("games-sheet-body").innerHTML = `<p class="msg">No games scored yet.</p>`;
    return;
  }
  $("games-sheet-body").innerHTML =
    gameStats(cells) + bigGameChart(cells, gameDetail.ids) + gameTable();
}

/* The five numbers the bar chart implies but never spells out. */
function gameStats(cells) {
  const total = cells.reduce((a, b) => a + b, 0);
  const won = cells.filter((v) => v > 0).length;
  const best = Math.max(...cells), worst = Math.min(...cells);
  const stats = [
    [`Net across these ${cells.length} cases`, `${eur(total)} EUR`, total < 0 ? "bad" : ""],
    ["Average per case", `${eur(total / cells.length)} EUR`, total < 0 ? "bad" : ""],
    ["Cases in profit", `${won} of ${cells.length}`, ""],
    [`Best case, game ${gameLabel(cells.indexOf(best))}`, `${eur(best)} EUR`, ""],
    [`Worst case, game ${gameLabel(cells.indexOf(worst))}`, `${eur(worst)} EUR`,
     worst < 0 ? "bad" : ""],
  ];
  return `<div class="statrow">${stats.map(([label, value, cls]) => `
    <div class="stat">
      <span>${escapeHtml(label)}</span>
      <b class="num ${cls}">${value}</b>
    </div>`).join("")}</div>`;
}

function gameLabel(i) {
  const ids = gameDetail && gameDetail.ids;
  return ids && ids[i] !== undefined ? ids[i] : i + 1;
}

/* The same bars, with room for a gridded money axis, every case labelled, and the running
   total drawn on top: the bars say what a case did, the line says where it left us. */
function bigGameChart(cells, ids) {
  const W = 1280, H = 460;
  const L = 78, R = 78, T = 26, B = 44;
  const hi = Math.max(...cells, 0), lo = Math.min(...cells, 0);
  const span = hi - lo || 1;
  const y = (v) => T + ((hi - v) / span) * (H - T - B);
  const zero = y(0);
  const slot = (W - L - R) / cells.length;
  const bw = Math.max(Math.min(slot * 0.6, 44), 3);
  const cx = (i) => L + slot * (i + 0.5);

  let run = 0;
  const cum = cells.map((v) => (run += v));
  const cHi = Math.max(...cum, 0), cLo = Math.min(...cum, 0);
  const cSpan = cHi - cLo || 1;
  const cy = (v) => T + ((cHi - v) / cSpan) * (H - T - B);

  const grid = axisTicks(lo, hi).map((v) => `
    <line x1="${L - 10}" y1="${y(v).toFixed(1)}" x2="${W - R + 10}" y2="${y(v).toFixed(1)}"
      stroke="${FAINT}" stroke-width="0.6" opacity="${v === 0 ? 0.85 : 0.28}"
      ${v === 0 ? 'stroke-dasharray="3 3"' : ""}/>
    <text x="${L - 16}" y="${(y(v) + 3.5).toFixed(1)}" fill="${FAINT}" font-family="${SANS}"
      font-size="10.5" text-anchor="end">${compact(v)}</text>`).join("");

  const bars = cells.map((v, i) => {
    const top = v >= 0 ? y(v) : zero;
    const h = Math.max(Math.abs(y(v) - zero), 1);
    return `<rect x="${(cx(i) - bw / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}"
      height="${h.toFixed(1)}" rx="3" fill="${v > 0 ? FOREST : CLAY}" opacity="0.92"
      ><title>Game ${gameLabel(i)}: ${eur(v)} EUR, running total ${eur(cum[i])} EUR</title></rect>`;
  }).join("");

  const path = cum.map((v, i) => `${i ? "L" : "M"}${cx(i).toFixed(1)} ${cy(v).toFixed(1)}`).join(" ");
  const dots = cum.map((v, i) =>
    `<circle cx="${cx(i).toFixed(1)}" cy="${cy(v).toFixed(1)}" r="3" fill="${MINT_DEEP}"
      ><title>After game ${gameLabel(i)}: ${eur(v)} EUR total</title></circle>`).join("");

  // Every case gets a label where they fit, otherwise every other one.
  const step = slot < 26 ? Math.ceil(26 / slot) : 1;
  const labels = cells.map((_, i) => (i % step && i !== cells.length - 1 ? "" : `
    <text x="${cx(i).toFixed(1)}" y="${H - B + 20}" fill="${FAINT}" font-family="${SANS}"
      font-size="10.5" text-anchor="middle">${gameLabel(i)}</text>`)).join("");

  return `<div class="bigchart">
    <div class="chartkey">
      <span><i class="sw forest"></i>Case won money</span>
      <span><i class="sw clay"></i>Case lost money</span>
      <span><i class="sw line"></i>Running total, right axis</span>
    </div>
    <svg viewBox="0 0 ${W} ${H}" width="100%" role="img"
      aria-label="Net result and running total for each of the ${cells.length} games scored so far">
      ${grid}
      ${bars}
      <path d="${path}" fill="none" stroke="${MINT_DEEP}" stroke-width="2"
        stroke-linejoin="round" stroke-linecap="round"/>
      ${dots}
      ${Math.abs(cy(cHi) - cy(cum[cum.length - 1])) > 14 ? `
        <text x="${W - R + 16}" y="${(cy(cHi) + 3.5).toFixed(1)}" fill="${MINT_DEEP}"
          font-family="${SANS}" font-size="10.5">peak ${compact(cHi)}</text>` : ""}
      <text x="${W - R + 16}" y="${(cy(cum[cum.length - 1]) + 3.5).toFixed(1)}" fill="${MINT_DEEP}"
        font-family="${SANS}" font-size="10.5" font-weight="500">${compact(cum[cum.length - 1])}
        </text>
      <text x="${L - 16}" y="${T - 10}" fill="${FAINT}" font-family="${SANS}" font-size="10"
        text-anchor="end">EUR</text>
      ${labels}
      <text x="${W / 2}" y="${H - 4}" fill="${FAINT}" font-family="${SANS}" font-size="10.5"
        text-anchor="middle">game</text>
    </svg>
  </div>`;
}

/* Four to six round gridlines covering the data, zero always among them. */
function axisTicks(lo, hi) {
  const span = hi - lo || 1;
  const raw = span / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].find((m) => m * mag >= raw) * mag;
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 0.01; v += step) {
    ticks.push(Math.abs(v) < step * 0.01 ? 0 : v);
  }
  if (!ticks.includes(0) && lo <= 0 && hi >= 0) ticks.push(0);
  return ticks;
}

/* One row per case: what it paid, where it left the total, where we placed in the field,
   and the opponents we did best and worst against. */
function gameTable() {
  const { cells, rivals } = gameDetail;
  let run = 0;
  const rows = cells.map((v, i) => {
    run += v;
    const field = rivals.map((r) => r.cells[i]).filter((n) => typeof n === "number");
    const place = field.length ? field.filter((n) => n > v).length + 1 : null;
    const opp = opponentSplit(i);
    return `<tr>
      <th scope="row">${gameLabel(i)}</th>
      <td class="num ${v < 0 ? "bad" : "good"}"><b>${eur(v)}</b></td>
      <td class="num">${eur(run)}</td>
      <td>${place ? `${ordinal(place)} of ${field.length}` : "—"}</td>
      <td>${opp.best}</td>
      <td>${opp.worst}</td>
    </tr>`;
  }).join("");

  const note = matchupRows === null
    ? `<p class="card-note">Loading the per-opponent split.</p>`
    : matchupRows.length
      ? ""
      : `<p class="card-note">The per-opponent split is unavailable right now.</p>`;

  return `${note}<div class="tablewrap"><table class="detail">
    <thead><tr>
      <th scope="col">Game</th><th scope="col">Net</th><th scope="col">Running total</th>
      <th scope="col">Our place that case</th><th scope="col">Best matchup</th>
      <th scope="col">Worst matchup</th>
    </tr></thead>
    <tbody>${rows}</tbody>
  </table></div>`;
}

/* Our best and worst net against a single opponent on that case. */
function opponentSplit(i) {
  if (!matchupRows || !matchupRows.length) return { best: "—", worst: "—" };
  const scored = matchupRows
    .filter((r) => typeof r.cells[i] === "number")
    .map((r) => ({ name: r.opponent, v: r.cells[i] }))
    .sort((a, b) => b.v - a.v);
  if (!scored.length) return { best: "—", worst: "—" };
  const cell = (o) => `${escapeHtml(o.name)} <em>${eur(o.v)}</em>`;
  return { best: cell(scored[0]), worst: cell(scored[scored.length - 1]) };
}

/* A hundred percent stacked bar: the segments account for every decision, nothing hidden. */
function stacked(total, segments) {
  const bar = segments.filter(([, n]) => n > 0).map(([label, n, cls]) =>
    `<div class="seg ${cls}" style="flex:${n}" title="${escapeHtml(label)}: ${n}"></div>`).join("");
  const legend = segments.map(([label, n, cls, note]) => `
    <div class="key">
      <span class="swatch ${cls}"></span>
      <div>
        <b>${n.toLocaleString("en-US")}</b> ${escapeHtml(label)}
        ${note ? `<em>${escapeHtml(note)}</em>` : ""}
      </div>
    </div>`).join("");
  return `<div class="stack">${bar}</div>
    <p class="stack-total">${total.toLocaleString("en-US")} line items in total</p>
    <div class="legend">${legend}</div>`;
}

/* Where each recorded case landed inside the sixty second window. One row per case, because
   real runs cluster in the first ten seconds and would collide on a shared line. */
function timeChart(runs) {
  if (!runs.length) return `<p class="msg">No timed runs on this machine.</p>`;
  const rows = runs.map((r) => `
    <div class="trow">
      <span class="tlabel">${escapeHtml(r.label)}</span>
      <div class="ttrack">
        <div class="tfill" style="width:${(r.seconds / BUDGET) * 100}%"></div>
      </div>
      <span class="tval">${r.seconds.toFixed(1)}s</span>
    </div>`).join("");
  return `<div class="times">${rows}</div>
    <div class="gauge-scale"><span>0s</span><span>30s</span><span>60s deadline</span></div>`;
}

/* ---------------- case file ---------------- */

let currentCase = null;

let allCases = [];

loaders.case = async () => {
  const { cases, can_run: canRun } = await (await fetch("/api/cases")).json();
  allCases = cases;

  const runBtn = $("run-now");
  runBtn.disabled = !canRun;
  runBtn.title = canRun
    ? "Parse, assess and price this case from scratch, right now."
    : NO_KEY;
  runBtn.addEventListener("click", runNow);

  $("case-search").addEventListener("input", drawChips);
  $("only-run").addEventListener("click", (e) => {
    const btn = e.currentTarget;
    btn.setAttribute("aria-pressed", btn.getAttribute("aria-pressed") !== "true");
    drawChips();
  });
  $("scroll-back").addEventListener("click", () => nudge(-1));
  $("scroll-fwd").addEventListener("click", () => nudge(1));
  $("case-track").addEventListener("scroll", updateArrows);
  addEventListener("resize", updateArrows);

  drawChips();
  const first = cases.find((c) => c.source === "played") || cases[0];
  if (first) selectCase(first.name);
};

function visibleCases() {
  const q = $("case-search").value.trim().toLowerCase();
  const onlyRun = $("only-run").getAttribute("aria-pressed") === "true";
  return allCases.filter((c) => {
    if (onlyRun && c.source !== "played") return false;
    return !q || c.title.toLowerCase().includes(q);
  });
}

function drawChips() {
  const shown = visibleCases();
  const track = $("case-track");
  track.innerHTML = shown.length
    ? shown.map((c) => `
        <button class="chip" data-case="${c.name}" data-run="${c.source === "played"}"
                aria-pressed="${c.name === currentCase}"
                title="${c.source === "played"
                  ? `${c.items} line items, decided in ${c.seconds}s`
                  : "Documents only, not run yet"}">${escapeHtml(c.title)}</button>`).join("")
    : `<span class="empty">No case matches that.</span>`;

  track.querySelectorAll("[data-case]").forEach((btn) => {
    btn.addEventListener("click", () => selectCase(btn.dataset.case));
  });

  const withRuns = allCases.filter((c) => c.source === "played").length;
  $("case-count").textContent =
    `${shown.length} of ${allCases.length} cases, ${withRuns} with results`;
  updateArrows();
}

function nudge(direction) {
  const track = $("case-track");
  track.scrollBy({ left: direction * track.clientWidth * 0.8 });
  // The scroll event lands a frame later; without this the opposite arrow stays disabled
  // and swallows the very next click.
  updateArrows();
}

function updateArrows() {
  const t = $("case-track");
  const room = t.scrollWidth - t.clientWidth;
  $("scroll-back").disabled = t.scrollLeft <= 1;
  $("scroll-fwd").disabled = room <= 1 || t.scrollLeft >= room - 1;
}

function markChip(name) {
  document.querySelectorAll("[data-case]").forEach((btn) => {
    const ours = btn.dataset.case === name;
    btn.setAttribute("aria-pressed", String(ours));
    // With a hundred cases the selected one is often off screen after a jump.
    if (ours) btn.scrollIntoView({ inline: "center", block: "nearest" });
  });
}

async function selectCase(name) {
  markChip(name);
  currentCase = name;
  const r = await fetch(`/api/cases/${name}`);
  if (!r.ok) return;
  render(await r.json());
}

async function runNow() {
  if (!currentCase) return;
  const btn = $("run-now");
  btn.disabled = true;
  btn.textContent = "Running";
  $("stage-log").textContent = "Reading the policy, the loss report and the invoices ...";
  try {
    const r = await fetch(`/api/cases/${currentCase}/run`, { method: "POST" });
    if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
    render(await r.json());
  } catch (e) {
    $("stage-log").textContent = `Run failed: ${e.message}`;
  } finally {
    btn.disabled = false;
    btn.textContent = "Run this case now";
  }
}

function render(c) {
  $("case-title").textContent = c.title;
  $("case-headline").textContent = c.headline || "";
  renderDocuments(c.documents || {});

  if (!c.submission.length) {
    $("sheet-title").textContent = "Not adjudicated yet";
    $("sheet-meta").textContent = "";
    $("lines").innerHTML =
      `<p class="msg" style="padding:22px 0">Press "Run this case now" to parse these
       documents, decide coverage and price every line.</p>`;
    $("tally").innerHTML = "";
    $("strip-key").hidden = true;
    $("doc-desc").textContent = (c.documents || {}).description || "Not on this machine.";
    playClock([], 0);
    return;
  }

  $("sheet-title").textContent = "Invoice, as adjudicated";
  const invoices = ((c.documents || {}).pages || []).filter((p) => p.positions.length).length;
  $("sheet-meta").textContent = invoices > 1
    ? `${c.items.length} line items across ${invoices} invoices`
    : `${c.items.length} line items`;

  const priced = Object.fromEntries(c.priced.map((e) => [e.position, e]));
  const subs = Object.fromEntries(c.submission.map((s) => [s.position, s]));
  const covered = c.submission.filter((s) => s.charge > 0);
  const zero = c.submission.length - covered.length;

  const scale = caseScale(c.priced, c.submission);
  $("strip-key").hidden = !scale;
  $("lines").innerHTML = c.items.map((it) => {
    const e = priced[it.position] || {};
    const s = subs[it.position] || { charge: 0, limit: 0 };
    const out = e.p_covered !== undefined ? e.p_covered < 0.5 : s.charge === 0;
    const { clause, rest } = splitClause(e.reasoning || "", !out);
    const verdict = e.verdict && e.verdict !== "zero"
      ? `<span class="verdict ${e.verdict}" title="${e.verdict === "fair"
          ? "The tournament later revealed the true fair value was at or above what we charged."
          : "The tournament later revealed we charged above the true fair value."}">${
          e.verdict === "fair" ? "at or under fair value" : "above fair value"}</span>` : "";
    const fair = e.median > 0
      ? `${eur(e.median)} <span style="opacity:.55">&plusmn;${Math.round(e.sigma * 100)}%</span>`
      : "not covered";
    return `
      <div class="line ${out ? "out" : ""}">
        <span class="pos">${it.position}</span>
        <div>
          <div class="desc">${escapeHtml(it.description)}${verdict}</div>
          ${qtyLine(it)}
          ${strip(e, s, scale)}
          <div class="note">
            <span class="clause">${escapeHtml(clause)}</span>
            <p>${escapeHtml(rest)}</p>
          </div>
        </div>
        <span class="money ${out ? "zero" : ""}" style="font-size:11.5px;text-align:left">${fair}</span>
        <span class="money ${out ? "zero" : ""}">${money(s.charge)}</span>
        <span class="money ${out ? "zero" : ""}">${money(s.limit)}</span>
      </div>`;
  }).join("");

  const total = covered.reduce((n, s) => n + s.charge, 0);
  const rows = [
    ["Line items", c.items.length],
    ["Priced", covered.length],
    ["Refused, value zero", zero],
    ["Total charged", `${eur(total)} EUR`],
    ["Time to submission", `${c.seconds_total} s`],
  ];
  if (c.tokens) rows.push(["Model tokens", c.tokens.toLocaleString("en-US")]);
  if (c.outcome) {
    rows.push(["Placed", `${c.outcome.rank} of ${c.outcome.field}`]);
    rows.push(["Net on this case", `${eur(c.outcome.net)} EUR`]);
  }
  $("tally").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");

  $("doc-desc").textContent =
    (c.documents || {}).description || "Case documents are not on this machine.";

  playClock(c.stages || [], c.seconds_total);
}

/* Source documents. A case often holds several invoices from different trades, so each page
   says who issued it and which positions sit on it. */
function renderDocuments(d) {
  const pages = d.pages || [], photos = d.photos || [];
  if (!pages.length && !photos.length) {
    $("doc-pages").innerHTML = `<p class="msg">Not on this machine.</p>`;
    return;
  }
  const range = (ps) => {
    if (!ps.length) return "";
    const runs = [];
    ps.slice().sort((a, b) => a - b).forEach((n) => {
      const last = runs[runs.length - 1];
      if (last && n === last[1] + 1) last[1] = n;
      else runs.push([n, n]);
    });
    return runs.map(([a, b]) => (a === b ? a : `${a} to ${b}`)).join(", ");
  };
  $("doc-pages").innerHTML =
    pages.map((pg, i) => `
      <figure class="doc">
        <button class="doc-open" data-src="${pg.url}"
                aria-label="Enlarge ${pg.issuer || `page ${i + 1}`}">
          <img src="${pg.url}" alt="Invoice from ${escapeHtml(pg.issuer || "unknown issuer")}">
        </button>
        <figcaption>
          <b>${escapeHtml(pg.issuer || `Page ${i + 1}`)}</b>
          ${pg.invoice_no ? `<span>Invoice ${escapeHtml(pg.invoice_no)}</span>` : ""}
          ${pg.positions.length ? `<span>Positions ${range(pg.positions)}</span>` : ""}
        </figcaption>
      </figure>`).join("")
    + photos.map((src) => `
      <figure class="doc">
        <button class="doc-open" data-src="${src}" aria-label="Enlarge the loss photo">
          <img src="${src}" alt="Photograph of the damage">
        </button>
        <figcaption><b>Loss photo</b></figcaption>
      </figure>`).join("");

  $("doc-pages").querySelectorAll(".doc-open").forEach((btn) => {
    btn.addEventListener("click", () => openLightbox(btn.dataset.src, btn.querySelector("img").alt));
  });
}

function openLightbox(src, alt) {
  $("lightbox-img").src = src;
  $("lightbox-img").alt = alt;
  $("lightbox").hidden = false;
  $("lightbox-close").focus();
}

function closeLightbox() {
  $("lightbox").hidden = true;
  $("lightbox-img").src = "";
}

$("lightbox-close").addEventListener("click", closeLightbox);
$("lightbox").addEventListener("click", (e) => { if (e.target === $("lightbox")) closeLightbox(); });
addEventListener("keydown", (e) => { if (e.key === "Escape") closeLightbox(); });

/* the sixty second clock */
let clockTimers = [];

function playClock(stages, total) {
  // Switching cases mid-replay must not let the old case's timers write over the new one.
  clockTimers.forEach(clearTimeout);
  clockTimers = [];
  $("clock").hidden = !stages.length;
  if (!stages.length) return;

  const holder = $("clock-stages");
  let lastLabel = -Infinity;
  holder.innerHTML = stages.map((s) => {
    const show = s.total - lastLabel > BUDGET * 0.035;
    if (show) lastLabel = s.total;
    return `<div class="stage" style="left:${(s.total / BUDGET) * 100}%">
      ${show ? `<em>${s.total.toFixed(1)}s</em>` : ""}<i></i>
    </div>`;
  }).join("");
  const marks = [...holder.children];
  const used = $("clock-used");
  used.style.width = "0";
  $("clock-now").textContent = "";
  $("stage-log").textContent = "";

  if (reduced) {
    marks.forEach((m) => m.classList.add("on"));
    used.style.width = `${(total / BUDGET) * 100}%`;
    $("clock-now").textContent = `${total.toFixed(2)} s used`;
    $("stage-log").textContent = stages.map((s) => s.label).join("  ·  ");
    return;
  }

  requestAnimationFrame(() => (used.style.width = `${(total / BUDGET) * 100}%`));
  stages.forEach((s, i) => {
    clockTimers.push(setTimeout(() => {
      marks[i].classList.add("on");
      $("clock-now").textContent = `${s.total.toFixed(2)} s used`;
      $("stage-log").textContent = s.label;
    }, (s.total / REPLAY) * 1000 + 120));
  });
  clockTimers.push(setTimeout(() => {
    $("clock-now").textContent = `${total.toFixed(2)} s used of ${BUDGET}`;
    $("stage-log").textContent = "Submitted with " + (BUDGET - total).toFixed(1) + " s to spare.";
  }, (total / REPLAY) * 1000 + 420));
}

/* the signature element: one belief per line, with a and b marked on it */
/* One scale for the whole case, logarithmic so a 25 EUR line and a 700 EUR line are both
   legible. Position then means value and width means uncertainty, instead of every row being
   normalised to itself and coming out identical. */
function caseScale(priced, submission) {
  const subs = Object.fromEntries(submission.map((x) => [x.position, x]));
  const values = [];
  priced.forEach((e) => {
    if (!e.median || e.median <= 0) return;
    const sub = subs[e.position] || { charge: 0, limit: 0 };
    values.push(e.median * Math.exp(-Z90 * e.sigma), e.median * Math.exp(Z90 * e.sigma));
    [sub.charge, sub.limit].forEach((v) => v > 0 && values.push(v));
  });
  if (!values.length) return null;
  const lo = Math.min(...values) / 1.2;
  const hi = Math.max(...values) * 1.2;
  const span = Math.log(hi) - Math.log(lo) || 1;
  return (v) => (v <= 0 ? 3 : ((Math.log(v) - Math.log(lo)) / span) * 254 + 3);
}

function strip(e, s, scale) {
  if (!e.median || e.median <= 0) {
    return `<svg class="strip" viewBox="0 0 260 20" width="100%" height="20" role="img"
        aria-label="Not covered: no fair value, and we accept nothing">
      <circle cx="3" cy="15" r="3.5" fill="${CLAY}"/>
      <text x="13" y="18.5" fill="${CLAY}" font-family="${SANS}" font-size="9"
            font-weight="500">Not covered, we pay nothing</text></svg>`;
  }
  const p10 = e.median * Math.exp(-Z90 * e.sigma);
  const p90 = e.median * Math.exp(Z90 * e.sigma);
  const x = scale || ((v) => (v / (Math.max(p90, s.charge, s.limit) * 1.1)) * 254 + 3);
  // Where the true value actually landed, once the tournament graded the case.
  const c = e.verdict === "fraud" ? CLAY : FOREST;
  return `<svg class="strip" viewBox="0 0 260 20" width="100%" height="20" role="img"
      aria-label="Fair value most likely between ${eur(p10)} and ${eur(p90)} euro. We charge
      ${eur(s.charge)} and accept up to ${eur(s.limit)}.">
    <line x1="0" y1="15" x2="260" y2="15" stroke="#e6e6e0"/>
    <rect x="${x(p10)}" y="8" width="${Math.max(x(p90) - x(p10), 1.5)}" height="7" rx="2"
          fill="${MINT}"/>
    <line x1="${x(e.median)}" y1="6" x2="${x(e.median)}" y2="15" stroke="${c}" opacity="0.5"/>
    <line x1="${x(s.limit)}" y1="4" x2="${x(s.limit)}" y2="15" stroke="${CLAY}"
          stroke-width="1.4" stroke-dasharray="2.5 2"/>
    <polygon points="${x(s.charge)},6 ${x(s.charge) - 4.5},15 ${x(s.charge) + 4.5},15" fill="${c}"/>
  </svg>`;
}

/* ---------------- decision engine: the pipeline, live ---------------- */

/* One source of truth for the picture: the grid slot of every component and the edges between
   them. It mirrors c2f/run.py, so a step that moves in the code moves here and nowhere else. */
const NODES = [
  { id: "policy", col: 1, row: 1, label: "Policy", sub: "policy.txt", pick: ".txt,text/plain" },
  { id: "description", col: 1, row: 2, label: "Loss report", sub: "description.txt",
    pick: ".txt,text/plain" },
  { id: "invoice", col: 1, row: 3, label: "Invoice", sub: "invoices.pdf", pick: ".pdf" },
  { id: "photo", col: 1, row: 4, label: "Loss photo", sub: "optional", pick: "image/*" },
  { id: "load", col: 2, row: 2, label: "Read documents", sub: "case.load",
    from: ["policy", "description", "invoice", "photo"] },
  { id: "extract", col: 3, row: 1, label: "Extract line items", sub: "invoice.parse", from: ["load"] },
  { id: "prices", col: 3, row: 3, label: "Market prices", sub: "data/prices.csv" },
  { id: "lessons", col: 3, row: 4, label: "Past verdicts", sub: "assess.lessons" },
  { id: "prompt", col: 4, row: 2, label: "Prompt assembly", sub: "assess_once",
    from: ["load", "extract", "prices", "lessons"] },
  { id: "assess-1", col: 5, row: 2, label: "Agent 1", sub: "one of three",
    from: ["prompt"] },
  { id: "assess-2", col: 5, row: 3, label: "Agent 2", sub: "one of three",
    from: ["prompt"] },
  { id: "assess-3", col: 5, row: 4, label: "Agent 3", sub: "one of three",
    from: ["prompt"] },
  { id: "caps", col: 7, row: 1, label: "Keyword caps", sub: "assess.apply_caps",
    from: ["aggregate", "extract"] },
  { id: "aggregate", col: 6, row: 2, label: "Combine", sub: "assess.aggregate",
    from: ["assess-1", "assess-2", "assess-3"] },
  { id: "calibration", col: 6, row: 3, label: "Calibration", sub: "calibrate.calibration" },
  { id: "calibrate", col: 7, row: 2, label: "Shift medians", sub: "Calibration.apply",
    from: ["caps", "calibration"] },
  { id: "price", col: 7, row: 3, label: "Charge and limit", sub: "pricing.decide",
    from: ["calibrate"] },
  { id: "submission", col: 7, row: 4, label: "Submission", sub: "api.submit", from: ["price"] },
];

const INPUTS = NODES.filter((n) => n.pick).map((n) => n.id);
const node = Object.fromEntries(NODES.map((n) => [n.id, n]));
const shown = {};        // last event per node, and what the drawer reads
const upload = {};       // policy and description as text, invoice and photo as File
let openNode = null;
let running = false;
let emptyBody = "";      // the drawer's own placeholder, kept so deselecting can put it back
let verdict = "";        // the result line of the last run, kept until something changes

loaders.engine = async () => {
  $("pipe").insertAdjacentHTML("beforeend", NODES.map(nodeHtml).join(""));
  emptyBody = $("ins-body").innerHTML;
  $("pipe").querySelectorAll("[data-node]").forEach((btn) =>
    btn.addEventListener("click", () =>
      (openNode === btn.dataset.node ? deselect() : inspect(btn.dataset.node))));
  $("pipe").querySelectorAll("[data-file]").forEach((input) =>
    input.addEventListener("change", () => take(input.dataset.file, input.files[0])));
  INPUTS.forEach(dropTarget);
  $("pipe-folder-input").addEventListener("change", (e) => takeFolder(e.target.files));
  $("pipe-run").addEventListener("click", runPipeline);
  addEventListener("resize", drawWires);
  drawWires();

  // Without a model key the run cannot happen at all, so say so before anything is uploaded.
  const { can_run: canRun } = await (await fetch("/api/cases")).json();
  if (!canRun) {
    $("pipe-status").textContent = NO_KEY;
    $("pipe-run").dataset.blocked = "true";
  }
  ready();
};

function nodeHtml(n) {
  return `<div class="node" id="node-${n.id}" data-state="idle"
       style="grid-column:${n.col};grid-row:${n.row}">
    <button class="nhit" data-node="${n.id}">
      <b>${n.label}</b>
      <span class="nsum"></span>
    </button>
    <span class="nsec num"></span>
  </div>`;
}

/* ---- the four inputs ---- */

function dropTarget(id) {
  const el = $(`node-${id}`);
  const over = (on) => (e) => { e.preventDefault(); el.classList.toggle("over", on); };
  el.addEventListener("dragover", over(true));
  el.addEventListener("dragleave", over(false));
  el.addEventListener("drop", (e) => {
    over(false)(e);
    if (e.dataTransfer.files[0]) take(id, e.dataTransfer.files[0]);
  });
}

async function take(id, file) {
  if (!file) return;
  // Policy and description are text: read them here so they can also be pasted or edited.
  upload[id] = id === "policy" || id === "description" ? await file.text() : file;
  verdict = "";
  setNode(id, { status: "done", summary: describe(id, file) });
  if (openNode === id) inspect(id);
  ready();
}

/* A case folder holds exactly the four documents under known names, so picking the folder is
   the same as picking the four files. _pages holds our own renders, not case material. */
async function takeFolder(files) {
  const list = [...files].filter((f) => !f.webkitRelativePath.split("/").includes("_pages"));
  const first = (test) => list.find(test);
  const found = {
    policy: first((f) => /^policy.*\.txt$/i.test(f.name)),
    description: first((f) => /^description.*\.txt$/i.test(f.name)),
    invoice: first((f) => /\.pdf$/i.test(f.name)),
    photo: first((f) => /\.(png|jpe?g|webp)$/i.test(f.name)),
  };
  verdict = "";
  INPUTS.forEach((id) => {
    upload[id] = undefined;
    setNode(id, { status: "idle", summary: "" });
  });
  for (const id of INPUTS) if (found[id]) await take(id, found[id]);

  const folder = ((files[0] || {}).webkitRelativePath || "").split("/")[0] || "That folder";
  const missing = ["policy", "description", "invoice"].filter((id) => !found[id]);
  $("pipe-status").textContent = missing.length
    ? `${folder} has no ${missing.map((id) => node[id].label.toLowerCase()).join(", no ")}.`
    : `${folder}: ${INPUTS.filter((id) => found[id]).length} documents in.`;
}

function describe(id, file) {
  const text = upload[id];
  return typeof text === "string"
    ? `${file ? file.name + ", " : ""}${text.length.toLocaleString("en-US")} characters`
    : `${file.name}, ${Math.round(file.size / 1024)} kB`;
}

function ready() {
  const missing = ["policy", "description", "invoice"].filter((id) => !upload[id]);
  const blocked = $("pipe-run").dataset.blocked === "true";
  $("pipe-run").disabled = running || blocked || missing.length > 0;
  if (blocked || running) return;
  if (verdict) {
    $("pipe-status").textContent = verdict;
    return;
  }
  $("pipe-status").textContent = missing.length
    ? `Still missing: ${missing.map((id) => node[id].label.toLowerCase()).join(", ")}.`
    : upload.photo
      ? "Ready. Four documents in."
      : "Ready. The photo is optional, the assessment does not use one.";
}

/* ---- the run ---- */

async function runPipeline() {
  running = true;
  verdict = "";
  $("pipe-run").disabled = true;
  $("pipe-clock").textContent = "";
  $("pipe-status").textContent = "Uploading the documents ...";
  NODES.filter((n) => !n.pick).forEach((n) => setNode(n.id, { status: "idle", summary: "" }));

  try {
    const res = await fetch("/api/pipeline/run", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        policy: upload.policy,
        description: upload.description,
        invoice_pdf: await b64(upload.invoice),
        image: upload.photo ? await b64(upload.photo) : null,
        image_name: upload.photo ? upload.photo.name : "photo.png",
      }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    $("pipe-status").textContent = "Running.";
    await consume(res.body.getReader());
  } catch (e) {
    verdict = `Run failed: ${e.message}`;
  } finally {
    running = false;
    ready();
  }
}

/* One JSON event per line, so a component lights up the moment it is done rather than when
   the whole case is. A chunk can end mid-line, so the tail is carried to the next read. */
async function consume(reader) {
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop();
    lines.filter(Boolean).forEach((line) => handle(JSON.parse(line)));
  }
}

function handle(ev) {
  if (ev.node !== "*") {
    setNode(ev.node, ev);
    if (ev.status === "running") $("pipe-status").textContent = `${node[ev.node].label} ...`;
    return;
  }
  if (ev.status === "error") {
    // Whatever was in flight is what broke.
    NODES.filter((n) => shown[n.id] && shown[n.id].status === "running")
      .forEach((n) => setNode(n.id, { status: "error", summary: ev.message }));
    verdict = ev.message;
    $("pipe-status").textContent = verdict;
    return;
  }
  $("pipe-clock").textContent = `${ev.seconds_total.toFixed(2)} s`;
  verdict = `${ev.calls} model calls, `
    + `${ev.tokens.toLocaleString("en-US")} tokens.`;
  $("pipe-status").textContent = verdict;
  if (!openNode) inspect("price");
}

function setNode(id, ev) {
  const el = $(`node-${id}`);
  if (!el) return;
  shown[id] = ev.status === "running" ? { ...ev } : { ...shown[id], ...ev };
  el.dataset.state = ev.status;
  el.querySelector(".nsum").textContent = ev.summary || "";
  el.querySelector(".nsec").textContent = ev.seconds != null ? `${ev.seconds.toFixed(2)}s` : "";
  drawWires();
  if (openNode === id) inspect(id);
}

function b64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error(`could not read ${file.name}`));
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.readAsDataURL(file);
  });
}

/* ---- the wires ---- */

/* Edges are drawn from the laid out boxes rather than placed by hand, so the diagram survives
   a reflow, a new node or a narrower window without anyone moving coordinates. */
function drawWires() {
  const pipe = $("pipe");
  const box = (id) => {
    const el = $(`node-${id}`);
    return { l: el.offsetLeft, t: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight };
  };
  const paths = NODES.flatMap((n) => (n.from || []).map((src) => {
    const a = box(src), b = box(n.id);
    const state = shown[n.id] && shown[n.id].status === "running" ? "flow"
      : shown[src] && shown[src].status === "done" ? "done" : "idle";
    const d = a.l + a.w <= b.l ? sideways(a, b) : vertical(a, b);
    const dim = openNode && src !== openNode && n.id !== openNode ? ' class="dim"' : "";
    return `<path d="${d}" data-state="${state}"${dim}/>`;
  }));
  $("wires").setAttribute("width", pipe.clientWidth);
  $("wires").setAttribute("height", pipe.clientHeight);
  $("wires").innerHTML = paths.join("");
}

function sideways(a, b) {
  const x1 = a.l + a.w, y1 = a.t + a.h / 2, x2 = b.l, y2 = b.t + b.h / 2;
  const bend = Math.max(16, (x2 - x1) / 2);
  return `M${x1},${y1}C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`;
}

/* Two nodes in the same column: leave from the face that points at the target. */
function vertical(a, b) {
  const up = b.t + b.h <= a.t;
  const x1 = a.l + a.w / 2, x2 = b.l + b.w / 2;
  const y1 = up ? a.t : a.t + a.h, y2 = up ? b.t + b.h : b.t;
  const bend = up ? -14 : 14;
  return `M${x1},${y1}C${x1},${y1 + bend} ${x2},${y2 - bend} ${x2},${y2}`;
}

/* ---- the drawer ---- */

function inspect(id) {
  openNode = id;
  // What this component reads and what reads it. Everything else steps back.
  const near = new Set([id, ...(node[id].from || [])]);
  NODES.forEach((n) => (n.from || []).includes(id) && near.add(n.id));
  $("pipe").querySelectorAll(".node").forEach((el) => {
    const which = el.id.replace("node-", "");
    el.classList.toggle("open", which === id);
    el.classList.toggle("dim", !near.has(which));
  });
  drawWires();
  const ev = shown[id] || {};
  $("ins-title").textContent = node[id].label;
  $("ins-note").textContent = ev.summary || node[id].sub;
  $("ins-body").innerHTML = (views[id] || views[id.replace(/-\d$/, "-n")] || fallbackView)(
    ev.detail, ev, id);
  bindDrawer();
  if (id === "load") thumbnails();
  if (id === "price") priceView(ev.detail);
}

function deselect() {
  openNode = null;
  $("pipe").querySelectorAll(".node").forEach((el) => el.classList.remove("open", "dim"));
  $("ins-title").textContent = "Nothing selected";
  $("ins-note").textContent = "";
  $("ins-body").innerHTML = emptyBody;
  drawWires();
}

function fallbackView(detail, ev) {
  if (ev.status === "error") return `<p class="msg" style="color:var(--clay)">${escapeHtml(ev.message || "failed")}</p>`;
  return detail ? `<pre class="raw">${escapeHtml(JSON.stringify(detail, null, 2))}</pre>`
    : `<p class="msg">Nothing yet. This component has not run.</p>`;
}

function tbl(head, rows) {
  return `<div class="tblwrap"><table class="grid">
    <thead><tr>${head.map((h, i) => `<th${i ? ' class="r"' : ""}>${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c, i) =>
      `<td${i ? ' class="r num"' : ""}>${c}</td>`).join("")}</tr>`).join("")}</tbody>
  </table></div>`;
}

const views = {
  policy: (d, ev, id) => textView(id, "The conditions of cover, read literally by the model."),
  description: (d, ev, id) => textView(id, "What happened, in the insured's words."),
  invoice: () => fileView("invoice", "Every page is rendered at 110 dpi and parsed for its table."),
  photo: () => fileView("photo", "Kept with the case. The assessment deliberately does not use "
    + "it: photos carry no item level evidence and pull the prices down."),

  load: (d) => !d ? fallbackView(d, {}) : `
    <dl class="tally">
      <dt>Policy</dt><dd>${d.policy_chars.toLocaleString("en-US")} characters</dd>
      <dt>Loss report</dt><dd>${d.description_chars.toLocaleString("en-US")} characters</dd>
      <dt>Invoice text layer</dt><dd>${d.invoice_chars.toLocaleString("en-US")} characters</dd>
      <dt>Pages rendered</dt><dd>${d.pages.length}</dd>
      <dt>Photos</dt><dd>${d.photos.length}</dd>
    </dl>
    <div class="thumbs">${[...d.pages, ...d.photos].map((src, i) => `
      <button class="thumb" data-src="${src}" aria-label="Enlarge page ${i + 1}">
        <img src="${src}" alt="Case document ${i + 1}"></button>`).join("")}</div>`,

  extract: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">${d.fallback
      ? "The table parser could not read this layout, so the model read the pages instead."
      : "Read deterministically off the PDF table. No model call, no cost, no latency."}</p>
    ${tbl(["Pos", "Description", "Qty", "Unit"], d.items.map((i) =>
      [i.position, escapeHtml(i.description), fmtQty(i.quantity), escapeHtml(i.unit || "")]))}`,

  prices: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">Raw market data handed to the prompt, ${d.trades.length} trades:
      ${d.trades.join(", ")}.</p>
    <div class="scroller">${tbl(["Trade", "Item", "Unit", "Low", "Median", "High"],
      d.rows.map((r) => r.split(",").map(escapeHtml)))}</div>`,

  lessons: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">What the same expert decided on earlier, unrelated claims. This is the
      retrieval step: it moves the net result more than any other line in the prompt.</p>
    <div class="scroller"><ul class="lessons">${d.lines.map((l) =>
      `<li>${escapeHtml(l.replace(/^- /, ""))}</li>`).join("")}</ul></div>`,

  calibration: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">Fitted on the games already reviewed: how far our medians sat from the
      expert's value, and how wide the residuals were.</p>
    <dl class="tally">
      ${Object.entries(d.shifts).map(([k, v]) =>
        `<dt>Shift, ${k}</dt><dd>${v > 0 ? "+" : ""}${(100 * (Math.exp(v) - 1)).toFixed(0)}%</dd>`).join("")}
      ${Object.entries(d.trade_shifts || {}).map(([k, v]) =>
        `<dt>Shift, ${k}</dt><dd>${v > 0 ? "+" : ""}${(100 * (Math.exp(v) - 1)).toFixed(0)}%</dd>`).join("")}
      <dt>Residual spread</dt><dd>${d.spread.toFixed(3)}</dd>
      <dt>Sigma floor</dt><dd>${d.sigma_floor.toFixed(2)}</dd>
    </dl>`,

  prompt: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">One prompt is assembled from all four sources and sent ${d.copies} times
      at once. The three calls are identical: the spread between their answers is what the next
      step turns into uncertainty.</p>
    <dl class="tally">
      <dt>Policy</dt><dd>${d.policy_chars.toLocaleString("en-US")} characters</dd>
      <dt>Loss report</dt><dd>${d.description_chars.toLocaleString("en-US")} characters</dd>
      <dt>Line items</dt><dd>${d.items}</dd>
      <dt>Market prices</dt><dd>${d.price_rows} rows</dd>
      <dt>Past verdicts</dt><dd>${d.verdicts}</dd>
      <dt>Photos</dt><dd>none, by choice</dd>
    </dl>`,

  "assess-n": (d, ev) => !d ? fallbackView(d, ev) : `
    ${d.call ? `<dl class="tally">
      <dt>Model</dt><dd>${escapeHtml(d.call.model)}</dd>
      <dt>Thinking</dt><dd>${escapeHtml(d.call.effort)}</dd>
      <dt>Tokens in</dt><dd>${(d.call.input_tokens || 0).toLocaleString("en-US")}</dd>
      <dt>Tokens out</dt><dd>${(d.call.output_tokens || 0).toLocaleString("en-US")}</dd>
      <dt>Seconds</dt><dd>${(d.call.seconds || 0).toFixed(2)}</dd>
    </dl>` : ""}
    <p class="card-note">This one run's own numbers, before the ensemble is combined.</p>
    ${tbl(["Pos", "Covered", "p10", "Median", "p90", "Trade"], d.items.map((a) => [
      a.position, pct(a.p_covered), eur(a.price_p10), eur(a.price_median), eur(a.price_p90),
      escapeHtml(a.trade || ""),
    ]))}`,

  aggregate: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">Mean coverage, geometric mean median, and a sigma widened by how far
      the three runs disagreed. Disagreement between runs is uncertainty, so it is priced.</p>
    ${tbl(["Pos", "Covered", "Median", "Sigma"], d.items.map((e) =>
      [e.position, pct(e.p_covered), eur(e.median), e.sigma.toFixed(2)]))}`,

  caps: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">Keyword checks the model keeps getting wrong: ancillary fees, drying
      equipment billed twice, preventive work, and lines with no quantity, which are listed but
      not claimed. Only the last one caps coverage outright.</p>
    ${Object.keys(d.flags).length
      ? `<ul class="lessons">${Object.entries(d.flags).map(([p, f]) =>
          `<li>Position ${p}: ${f.join(", ")}${d.hard.includes(+p) ? " (capped)" : ""}</li>`).join("")}</ul>`
      : `<p class="msg">Nothing flagged on this invoice.</p>`}`,

  calibrate: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">Every median moves by the shift fitted on past games, and sigma is
      floored at the residual spread so the pricing never trusts a belief more than the record
      says it should.</p>
    ${tbl(["Pos", "Median before", "Median after", "Sigma"], d.items.map((e) =>
      [e.position, eur(e.median_before), eur(e.median), e.sigma.toFixed(2)]))}`,

  price: () => `
    <div class="pricegrid">
      <div>
        <svg id="engine-plot" viewBox="0 0 620 300" width="100%" role="img"
             aria-label="Belief about the fair value of this line, with charge and limit marked"></svg>
        <div class="outs">
          <div class="a"><span>Charge a</span><b id="out-a">&mdash;</b></div>
          <div class="b"><span>Limit b</span><b id="out-b">&mdash;</b></div>
          <div><span>80% interval</span><b class="num" id="out-i" style="font-size:19px">&mdash;</b></div>
        </div>
      </div>
      <div class="pricelist scroller" id="price-list"></div>
    </div>
    <p class="eyebrow" style="margin:26px 0 10px">Why the limit sits at two thirds</p>
    <table class="quad">
      <thead><tr><th></th><th>Line is fair</th><th>Line is inflated</th></tr></thead>
      <tbody>
        <tr><th>Accept</th>
          <td><b>Pay a</b>The correct outcome.</td>
          <td class="bad"><b>Pay a</b>The whole charge leaks out.</td></tr>
        <tr><th>Reject</th>
          <td class="bad"><b>Pay 1.5 a</b>A wrongful rejection costs half again.</td>
          <td><b>Pay nothing</b>The correct outcome.</td></tr>
      </tbody>
    </table>
    <p class="lede" style="font-size:13px;margin-top:12px">Being wrong about a fair line costs
      0.5 a. Being wrong about an inflated one costs a. Rejecting is only worth it below one
      chance in three, not one in two, so b is the quantile where the line is still twice as
      likely fair as not.</p>`,

  submission: (d) => !d ? fallbackView(d, {}) : `
    <p class="card-note">Exactly what a live run would PUT to the tournament. Nothing was sent
      from this page.</p>
    ${tbl(["Pos", "Charge a", "Limit b"], d.submission.map((s) =>
      [s.position, eur(s.charge), eur(s.limit)]))}`,
};

function textView(id, note) {
  const text = upload[id] || "";
  return `<p class="card-note">${note}</p>
    <label class="npick">Choose a .txt
      <input type="file" accept=".txt,text/plain" data-file="${id}" hidden></label>
    <textarea class="paste" id="paste-${id}" spellcheck="false"
      placeholder="or paste the text here">${escapeHtml(text)}</textarea>`;
}

function fileView(id, note) {
  const file = upload[id];
  return `<p class="card-note">${note}</p>
    <label class="npick">${file ? "Replace" : "Choose"} a file
      <input type="file" accept="${node[id].pick}" data-file="${id}" hidden></label>
    <p class="msg" style="margin-top:12px">${file
      ? `${escapeHtml(file.name)}, ${Math.round(file.size / 1024)} kB`
      : "Nothing chosen yet."}</p>`;
}

/* The drawer is rewritten on every event, so its controls are bound after each render. */
function bindDrawer() {
  $("ins-body").querySelectorAll("[data-file]").forEach((input) =>
    input.addEventListener("change", () => take(input.dataset.file, input.files[0])));
  $("ins-body").querySelectorAll(".paste").forEach((area) =>
    area.addEventListener("input", () => {
      const id = area.id.replace("paste-", "");
      upload[id] = area.value;
      setNode(id, { status: area.value ? "done" : "idle", summary: describe(id, null) });
      ready();
    }));
}

function thumbnails() {
  $("ins-body").querySelectorAll(".thumb").forEach((btn) =>
    btn.addEventListener("click", () =>
      openLightbox(btn.dataset.src, btn.querySelector("img").alt)));
}

/* The pricing view: one real line item's belief, and the two numbers it turns into. */
function priceView(d) {
  if (!d) {
    $("ins-body").innerHTML = fallbackView(d, {});
    return;
  }
  $("price-list").innerHTML = d.items.map((it, i) => `
    <button class="priceline" data-i="${i}" aria-pressed="${i === 0}">
      <b>${it.position}. ${escapeHtml(it.description)}</b>
      <span>${pct(it.p_covered)} covered, median ${eur(it.median)}</span>
      <span class="ab">a ${eur(it.charge)} &middot; b ${it.limit > 0 ? eur(it.limit) : "reject"}</span>
    </button>`).join("");
  $("price-list").querySelectorAll(".priceline").forEach((btn) =>
    btn.addEventListener("click", () => {
      $("price-list").querySelectorAll(".priceline").forEach((b) =>
        b.setAttribute("aria-pressed", String(b === btn)));
      drawPrice(d.items[+btn.dataset.i], d.spread);
    }));
  if (d.items.length) drawPrice(d.items[0], d.spread);
}

async function drawPrice(item, spread) {
  const q = new URLSearchParams({
    median: item.median || 1,
    sigma: item.sigma,
    p_covered: item.p_covered,
    spread: spread,
  });
  const d = await (await fetch(`/api/price?${q}`)).json();
  $("out-a").textContent = item.charge > 0 ? eur(item.charge) : "0";
  $("out-b").textContent = item.limit > 0 ? eur(item.limit) : "0";
  $("out-i").textContent = `${eur(d.p10)} – ${eur(d.p90)}`;
  // The curves come from the belief, the two rules come from the run that was just made.
  plot({ ...d, a: item.charge, b: item.limit });
}

function plot(d) {
  const W = 620, H = 300, L = 30, R = 22, TOP = 52, base = H - 46;
  const max = d.grid[d.grid.length - 1];
  const x = (v) => L + (v / max) * (W - L - R);
  const y = (u) => base - u * (base - TOP);
  const path = (vals, scale = 1) =>
    vals.map((u, i) => `${i ? "L" : "M"}${x(d.grid[i]).toFixed(1)},${y(u * scale).toFixed(1)}`)
      .join("");

  const mark = (v, col, letter, name, dash, row) => v <= 0 ? "" : `
    <line x1="${x(v)}" y1="${TOP - 26 + row * 15}" x2="${x(v)}" y2="${base}" stroke="${col}"
          stroke-width="1.5" ${dash ? 'stroke-dasharray="3 3"' : ""}/>
    <text x="${x(v) + 6}" y="${TOP - 16 + row * 15}" fill="${col}" font-family="${SANS}"
          font-size="11" font-weight="500">${letter} ${eur(v)}
          <tspan fill="${DIM}" font-weight="400">${name}</tspan></text>`;

  const zero = d.covered === false
    ? `<text x="${W / 2}" y="${(TOP + base) / 2}" fill="${CLAY}" font-family="${SANS}"
             font-size="13" text-anchor="middle">Not covered: we accept nothing, and charge the
             flat uncovered rate.</text>`
    : "";

  $("engine-plot").innerHTML = `
    <path d="${path(d.density, 0.68)}L${x(max)},${base}L${x(0)},${base}Z"
          fill="${MINT}" opacity="0.4"/>
    <path d="${path(d.income)}" fill="none" stroke="${MINT_DEEP}" stroke-width="2.25"/>
    <line x1="${L}" y1="${base}" x2="${W - R}" y2="${base}" stroke="#e6e6e0"/>
    ${mark(d.a, FOREST, "a", "we charge", false, 0)}
    ${mark(d.b, CLAY, "b", "we accept up to", true, 1)}
    ${zero}
    <text x="${L}" y="${H - 24}" fill="${FAINT}" font-family="${SANS}" font-size="10">0 EUR</text>
    <text x="${W - R}" y="${H - 24}" fill="${FAINT}" font-family="${SANS}" font-size="10"
          text-anchor="end">${eur(max)} EUR</text>
    <text x="${L}" y="${H - 6}" font-family="${SANS}" font-size="10">
      <tspan fill="${FAINT}">Shaded: what the fair value probably is.</tspan>
      <tspan fill="${MINT_DEEP}" dx="8">Line: what charging that much is worth.</tspan></text>`;
}

/* ---------------- helpers ---------------- */

function splitClause(reasoning, covered) {
  // The assessment cites the policy clauses that decided the line. Those become the eyebrow,
  // and the lead-in that repeats them is trimmed off the body so nothing is said twice.
  reasoning = reasoning.replace(/^\[[^\]]*\]\s*/, "");  // the assessment prefixes the trade
  const refs = reasoning.match(/[1-9]\d*\.\d+(?:\.\d+)?(?:\([a-z]\))?/g) || [];
  const verb = covered ? "Covered" : "Excluded";
  const clause = refs.length ? `${verb} · ${refs.slice(0, 3).join("  ")}` : verb;
  let rest = reasoning.replace(
    /^(explicitly\s+)?(covered|excluded)\s+(under|up to the [^,;]+ under)\s+(clause\s+)?[\d.()a-z,/\s]*?(?=\s+(as|since|because|for|to|and the|regardless|\())/i,
    "");
  rest = rest.replace(/^[\s,;]+/, "");
  // A whole clause explanation in brackets reads better without them.
  const wrapped = rest.match(/^\((.+)\)\.?$/);
  if (wrapped) rest = wrapped[1] + ".";
  rest = rest ? rest[0].toUpperCase() + rest.slice(1) : reasoning;
  return { clause, rest };
}

function qtyLine(it) {
  const unit = (it.unit || "").replace(/^[-\u2013\u2014]$/, "");
  if (!it.quantity && !unit) return "";
  return `<span class="qty">${fmtQty(it.quantity)} ${escapeHtml(unit)}</span>`;
}

function money(v) { return v > 0 ? eur(v) : "—"; }
function fmtQty(q) { return Number.isInteger(q) ? String(q) : q.toFixed(2); }
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

loaded.add("result");
loaders.result();
setInterval(() => { if (!$("view-result").hidden) loaders.result(); }, 30000);
