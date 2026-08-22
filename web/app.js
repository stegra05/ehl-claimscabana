"use strict";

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
  document.querySelectorAll(".rail nav button").forEach((b) =>
    b.setAttribute("aria-current", String(b.dataset.view === name)));
  document.querySelectorAll(".view").forEach((v) =>
    (v.hidden = v.id !== `view-${name}`));
  if (!loaded.has(name) && loaders[name]) {
    loaded.add(name);
    loaders[name]();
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
    : "Needs a model key: set GEMINI_API_KEY in .env.";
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

/* ---------------- decision engine ---------------- */

const sliders = { median: "s-median", sigma: "s-sigma", cov: "s-cov", lim: "s-lim" };

loaders.engine = () => {
  Object.values(sliders).forEach((id) =>
    $(id).addEventListener("input", () => { paintLabels(); repriceSoon(); }));
  paintLabels();
  reprice();
};

function paintLabels() {
  $("v-median").textContent = $("s-median").value;
  $("v-sigma").textContent = (+$("s-sigma").value).toFixed(2);
  $("v-cov").textContent = pct(+$("s-cov").value);
  $("v-lim").textContent = (+$("s-lim").value) < 0.25 ? "tightly"
    : (+$("s-lim").value) < 0.5 ? "normally" : "loosely";
}

let pending;
function repriceSoon() {
  clearTimeout(pending);
  pending = setTimeout(reprice, 90);
}

async function reprice() {
  const q = new URLSearchParams({
    median: $("s-median").value,
    sigma: $("s-sigma").value,
    p_covered: $("s-cov").value,
    limit_sigma: $("s-lim").value,
  });
  const d = await (await fetch(`/api/price?${q}`)).json();
  $("out-a").textContent = d.a > 0 ? eur(d.a) : "0";
  $("out-b").textContent = d.b > 0 ? eur(d.b) : "0";
  $("out-i").textContent = `${eur(d.p10)} – ${eur(d.p90)}`;
  plot(d);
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
