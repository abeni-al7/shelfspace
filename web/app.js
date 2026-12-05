// shelfspace demo console. Plain DOM, text only (no innerHTML with data), so the strict CSP holds.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
};
const cents = (c) => (Math.abs(c) < 100 ? `${c}¢` : `$${(c / 100).toFixed(2)}`);
const dollars = (c) => `$${(c / 100).toFixed(2)}`;
const pct = (x, d = 1) => `${(x * 100).toFixed(d)}%`;
const uuid = () =>
  crypto.randomUUID ? crypto.randomUUID() : "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
    (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16));

const REASONS = {
  outranked: ["outranked", "a higher score took the slot"],
  paced: ["sat out", "spending ahead of the clock, skipped this auction to save budget"],
  budget_spent: ["out of budget", "today's budget is used up"],
  no_match: ["no match", "keywords and category do not fit this search"],
  below_reserve: ["below reserve", "bid is under the 5¢ reserve"],
  inactive: ["paused", "campaign is switched off"],
};

let live = null; // campaign id of the ad clicked last: the only item in full colour
let user = sessionStorage.getItem("shelf-user");
if (!user) {
  user = "web" + Math.random().toString(36).slice(2, 10);
  sessionStorage.setItem("shelf-user", user);
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (r.status === 429) throw new Error("Too many requests from this browser. Wait a second and try again.");
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail ? String(body.detail) : `The service answered ${r.status}.`);
  return body;
}

function post(kind, eventId, token) {
  return api(`/api/events/${kind}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ event_id: eventId, token }),
  });
}

// ---------- search ----------
async function search(q, category) {
  const sheet = $("#sheet");
  sheet.setAttribute("aria-busy", "true");
  $("#sheet-error").hidden = true;
  const params = new URLSearchParams({ q, user, slots: "2" });
  if (category) params.set("category", category);
  try {
    const r = await api(`/api/search?${params}`);
    renderSheet(q, r);
    renderNotes(r.explain);
    // An impression is logged for every sponsored slot actually shown.
    await Promise.all(r.sponsored.map((s) => post("impression", uuid(), s.token).catch(() => null)));
    await loadLedger();
  } catch (e) {
    const err = $("#sheet-error");
    err.textContent = e.message;
    err.hidden = false;
  } finally {
    sheet.setAttribute("aria-busy", "false");
  }
}

function renderSheet(q, r) {
  $("#sheet-query").textContent = q || "everything";
  const n = r.sponsored.length;
  $("#sheet-meta").textContent =
    `${n} sold · ${r.organic.length} results · auction ${r.took_ms.toFixed(2)} ms`;

  const sold = $("#sold");
  sold.replaceChildren();
  if (!n) {
    sold.append(el("p", "sold-empty", "No advertiser bid on this search, so the page carries results only."));
  }
  const winners = r.explain.winners;
  r.sponsored.forEach((s, i) => {
    const w = winners[i];
    const node = $("#tpl-sold").content.firstElementChild.cloneNode(true);
    node.dataset.campaign = w.campaign_id;
    $(".slot", node).textContent = `Sponsored · slot ${s.slot + 1}`;
    $(".sold-to", node).textContent = `sold to ${s.advertiser}`;
    $(".block-title", node).textContent = s.product.title;
    $(".block-price", node).textContent = `${dollars(s.product.price_cents)} · ${s.product.category}`;
    $(".block-rate", node).textContent = `Pays ${cents(w.price_cents)} a click · bid ${cents(w.bid_cents)}`;
    if (w.campaign_id === live) node.classList.add("live");
    const result = $(".block-result", node);
    const again = $(".act-again", node);
    const clickBtn = $(".act-click", node);
    let eventId = null;

    clickBtn.addEventListener("click", async () => {
      eventId = uuid();
      clickBtn.disabled = true;
      try {
        const res = await post("click", eventId, s.token);
        live = w.campaign_id;
        document.querySelectorAll(".block.live").forEach((b) => b.classList.remove("live"));
        node.classList.add("live");
        result.replaceChildren(stampFor(res));
        again.hidden = false;
        await loadLedger();
      } catch (e) {
        result.textContent = e.message;
      } finally {
        clickBtn.disabled = false;
      }
    });
    again.addEventListener("click", async () => {
      if (!eventId) return;
      again.disabled = true;
      try {
        const res = await post("click", eventId, s.token);
        result.replaceChildren(stampFor(res));
        await loadLedger();
      } catch (e) {
        result.textContent = e.message;
      } finally {
        again.disabled = false;
      }
    });
    sold.append(node);
  });

  const list = $("#organic");
  list.replaceChildren();
  if (!r.organic.length) list.append(el("li", "editorial-empty", "Nothing in the store matches this search."));
  for (const p of r.organic) {
    const li = el("li");
    li.append(el("div", "title", p.title), el("div", "by", `${p.brand} · ${p.category}`), el("div", "price", dollars(p.price_cents)));
    list.append(li);
  }
}

function stampFor(res) {
  const s = el("span", "stamp land");
  if (res.status === "accepted") {
    s.append("Charged ", el("span", "fig", cents(res.charged_cents)));
  } else if (res.status === "over_budget") {
    s.classList.add("free");
    s.textContent = "Not charged · budget used up";
  } else if (res.status === "duplicate") {
    s.classList.add("dup");
    s.textContent = "Same click seen before · not charged";
  } else {
    s.textContent = res.status;
  }
  return s;
}

// ---------- notes ----------
function renderNotes(x) {
  $("#elapsed").textContent = pct(x.day_elapsed, 0);
  const why = $("#why");
  why.replaceChildren();
  if (!x.winners.length) why.append(el("p", "notes-body", "No campaign matched this search, so no slot was sold."));
  x.winners.forEach((w, i) => {
    const box = el("div", "why");
    box.append(el("h4", null, `Slot ${i + 1}: ${w.advertiser}`));
    const dl = el("dl");
    const row = (k, v, cls) => dl.append(el("dt", null, k), el("dd", cls || null, v));
    row("Bid", cents(w.bid_cents));
    row("Expected click rate", pct(w.pctr, 2));
    row("Relevance", w.match === "category" ? "0.60 category only" : `${w.relevance.toFixed(2)} of the words`);
    row("Score", w.score.toFixed(3), "total");
    row("Next score below", w.next_score ? w.next_score.toFixed(3) : "none");
    row("Pays a click", cents(w.price_cents), "pays");
    box.append(dl);
    why.append(box);
  });
  const reasons = $("#reasons");
  reasons.replaceChildren();
  const order = ["outranked", "paced", "budget_spent", "no_match", "below_reserve", "inactive"];
  for (const k of order) {
    const n = x.losers[k];
    if (!n) continue;
    const dd = el("dd");
    dd.append(el("b", null, REASONS[k][0]), `: ${REASONS[k][1]}`);
    reasons.append(el("dt", null, String(n)), dd);
  }
}

// ---------- rate book ----------
async function loadLedger() {
  const r = await api("/api/campaigns");
  $("#day").textContent = new Date(r.day + "T00:00:00Z").toLocaleDateString("en-GB", {
    weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  });
  $("#elapsed").textContent = pct(r.day_elapsed, 0);
  const sel = $("#category");
  if (sel.options.length === 1) {
    for (const c of r.categories) sel.append(new Option(c, c));
  }
  const body = $("#ledger");
  const rows = [];
  for (const c of r.campaigns) {
    const tr = el("tr");
    if (c.id === live) tr.classList.add("live");
    if (!c.active) tr.classList.add("off");
    tr.append(el("td", "adv", c.advertiser), el("td", "prod", c.product), el("td", "num", cents(c.bid_cents)));
    const td = el("td");
    const wrap = el("div", "spend");
    const bar = el("div", "bar");
    bar.setAttribute("role", "img");
    bar.setAttribute("aria-label", `${cents(c.spent_cents)} of ${dollars(c.budget_cents)} spent; even pace would be ${pct(r.day_elapsed, 0)}`);
    const fill = el("div", "fill");
    const tick = el("div", "tick");
    fill.style.width = `${Math.min(100, (100 * c.spent_cents) / c.budget_cents)}%`;
    tick.style.left = `calc(${(100 * r.day_elapsed).toFixed(2)}% - 1px)`;
    bar.append(fill, tick);
    const fig = el("span", "fig");
    fig.append(cents(c.spent_cents), el("span", "of", ` of ${dollars(c.budget_cents)}`));
    if (c.spent_cents + 5 > c.budget_cents) fig.append(el("span", "full", "Full"));
    wrap.append(bar, fig);
    td.append(wrap);
    tr.append(
      td,
      el("td", "num", c.impressions.toLocaleString("en")),
      el("td", "num", c.clicks.toLocaleString("en")),
      el("td", "num", pct(c.pctr, 2)),
      el("td", "num", c.active ? pct(c.pace, 0) : "paused"),
    );
    rows.push(tr);
  }
  body.replaceChildren(...rows);
}

// ---------- wiring ----------
document.addEventListener("DOMContentLoaded", () => {
  const form = $("#search");
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    search($("#q").value.trim(), $("#category").value);
  });
  document.querySelectorAll(".pick").forEach((b) =>
    b.addEventListener("click", () => {
      $("#q").value = b.dataset.q;
      $("#category").value = "";
      search(b.dataset.q, "");
    }),
  );
  loadLedger().then(() => search($("#q").value.trim(), ""), (e) => {
    const err = $("#sheet-error");
    err.textContent = e.message;
    err.hidden = false;
  });
});
