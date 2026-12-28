// Support acts: search and the list-view line.
//
// Run with:  node --test frontend/tests/support-acts.test.js
//
// Two halves, each loaded into its own vm context like the other suites here:
//
//   filters.js — the search haystack (issue #103) and the helpers that turn the API's
//   support_artists value into the list-view line, including escaping. Scraped text goes
//   into innerHTML, and "&" alone appears in 64 production support_artists values.
//
//   app.js — the FullCalendar eventContent callback, captured from the options passed
//   to a stub Calendar, so the assertion is on the real template: the line appears in
//   the list view and the month tiles are left exactly as they were.

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILTERS_JS = path.join(__dirname, "..", "js", "filters.js");
const APP_JS = path.join(__dirname, "..", "js", "app.js");

function stubElement() {
  return {
    style: { setProperty() {} },
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener() {},
    querySelector: () => null,
    querySelectorAll: () => [],
    appendChild() {},
    remove() {},
    textContent: "",
    innerHTML: "",
  };
}

function baseSandbox() {
  return {
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    SITE_CONFIG: { city: null },
    // Timers never fire: nothing under test is scheduled, and a real timer would
    // outlive the test.
    setTimeout: () => 0,
    clearTimeout() {},
    // filters.js calls loadVenues() at load time. A fetch that never settles keeps
    // that out of the way without the retry path running.
    fetch: () => new Promise(() => {}),
    document: {
      getElementById: () => stubElement(),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener() {},
      activeElement: null,
      body: {},
    },
  };
}

function loadFilters() {
  const sandbox = baseSandbox();
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(FILTERS_JS, "utf8"), sandbox, { filename: FILTERS_JS });
  // activeFilters is a script-scope `let`, so it is reachable from code run in the same
  // context but is not a property of the sandbox.
  const visibleFor = (q, ev) => {
    sandbox.__q = q;
    sandbox.__ev = ev;
    return vm.runInContext("activeFilters.search = __q; _checkEventVisible(__ev, {})", sandbox);
  };
  return { sandbox, visibleFor };
}

function event(title, extra = {}) {
  return {
    id: "1",
    title,
    extendedProps: {
      name: title,
      artist: title,
      support_artists: null,
      venue_name: "Haw River Ballroom",
      venue_slug: "haw-river-ballroom",
      venue_city: "Saxapahaw",
      is_live_music: true,
      ...extra,
    },
  };
}

const F = loadFilters();

// ── search ───────────────────────────────────────────────────────────────────

test("search finds a show by its opener", () => {
  const ev = event("Rayland Baxter", { support_artists: "with Dylan LeBlanc" });
  assert.equal(F.visibleFor("dylan leblanc", ev), true);
  assert.equal(F.visibleFor("LeBlanc", ev), true);
});

test("search still finds the headliner and the venue", () => {
  const ev = event("Rayland Baxter", { support_artists: "with Dylan LeBlanc" });
  assert.equal(F.visibleFor("rayland", ev), true);
  assert.equal(F.visibleFor("haw river", ev), true);
});

test("search does not match a band that is on neither line", () => {
  const ev = event("Rayland Baxter", { support_artists: "with Dylan LeBlanc" });
  assert.equal(F.visibleFor("sun studies", ev), false);
});

test("a missing support_artists is not searched as the word null", () => {
  assert.equal(F.visibleFor("null", event("Slow Teeth")), false);
  assert.equal(F.visibleFor("undefined", event("Slow Teeth", { support_artists: undefined })), false);
});

// ── supportActsText ──────────────────────────────────────────────────────────

test("drops a leading w/ or with that the scraper kept", () => {
  const t = F.sandbox.supportActsText;
  assert.equal(t("w/ Gray Young, Delver"), "Gray Young, Delver");
  assert.equal(t("w/Gray Young"), "Gray Young");
  assert.equal(t("with Bobby Britt"), "Bobby Britt");
  assert.equal(t("With Riley Downing (of The Deslondes)"), "Riley Downing (of The Deslondes)");
  assert.equal(t("  Olympic Blvd, Tucker Wyatt  "), "Olympic Blvd, Tucker Wyatt");
});

test("keeps a name that merely starts with the letters w-i-t-h", () => {
  assert.equal(F.sandbox.supportActsText("Withered Hand"), "Withered Hand");
});

test("empty, missing and non-string values", () => {
  const t = F.sandbox.supportActsText;
  assert.equal(t(null), "");
  assert.equal(t(undefined), "");
  assert.equal(t(""), "");
  assert.equal(t("   "), "");
  assert.equal(t("w/ "), "");
  assert.equal(t(311), "311");
});

// ── supportActsHtml ──────────────────────────────────────────────────────────

test("renders the names alone, without a 'with'", () => {
  assert.equal(
    F.sandbox.supportActsHtml({ support_artists: "w/ Gray Young, Delver" }),
    '<span class="ev-support">Gray Young, Delver</span>'
  );
  assert.equal(
    F.sandbox.supportActsHtml({ support_artists: "Olympic Blvd, Tucker Wyatt" }),
    '<span class="ev-support">Olympic Blvd, Tucker Wyatt</span>'
  );
});

test("escapes scraped text", () => {
  const html = F.sandbox.supportActsHtml({
    support_artists: 'Cody Parks & The Dirty South <img src=x onerror=alert(1)> "live"',
  });
  assert.equal(
    html,
    '<span class="ev-support">Cody Parks &amp; The Dirty South ' +
      '&lt;img src=x onerror=alert(1)&gt; &quot;live&quot;</span>'
  );
  assert.ok(!html.includes("<img"));
});

test("renders nothing when there is no support act", () => {
  const h = F.sandbox.supportActsHtml;
  assert.equal(h({ support_artists: null }), "");
  assert.equal(h({ support_artists: "  " }), "");
  assert.equal(h({ support_artists: "with " }), "");
  assert.equal(h({}), "");
  assert.equal(h(undefined), "");
});

// ── per-venue override ─────────────────────────────────────────────────────

test("The Pinhook's support line is hidden", () => {
  const line = F.sandbox.supportActsLine;
  for (const value of ["Loud math rock", "w/ Femi The Femme / Gemynii", "Lucretia, Attack on Everest", null]) {
    assert.equal(line({ venue_slug: "the-pinhook", support_artists: value }), "", String(value));
    assert.equal(F.sandbox.supportActsHtml({ venue_slug: "the-pinhook", support_artists: value }), "");
  }
});

test("every other venue shows its support names", () => {
  const line = F.sandbox.supportActsLine;
  assert.equal(line({ venue_slug: "stancyks", support_artists: "w/ Gray Young, Delver" }), "Gray Young, Delver");
  assert.equal(line({ venue_slug: "haw-river-ballroom", support_artists: "with Bobby Britt" }), "Bobby Britt");
  assert.equal(line({ support_artists: "Lloyd" }), "Lloyd");
  assert.equal(line(undefined), "");
});

test("the override is a slug set that another venue can join", () => {
  // A script-scope const, so it is read from inside the context.
  const set = vm.runInContext("SUPPORT_LINE_HIDDEN_SLUGS", F.sandbox);
  assert.equal(set.has("the-pinhook"), true);
  assert.equal(set.has("stancyks"), false);
  set.add("stancyks");
  try {
    assert.equal(F.sandbox.supportActsLine({ venue_slug: "stancyks", support_artists: "w/ Delver" }), "");
  } finally {
    set.delete("stancyks");
  }
});

test("search still matches The Pinhook's support text", () => {
  const ev = event("Maple Stave / Weird God / COGS", {
    venue_slug: "the-pinhook", venue_name: "The Pinhook", support_artists: "Loud math rock",
  });
  assert.equal(F.visibleFor("math rock", ev), true);
});

// ── app.js eventContent ──────────────────────────────────────────────────────

function loadEventContent() {
  const sandbox = baseSandbox();
  const ready = [];
  sandbox.document.addEventListener = (type, fn) => { if (type === "DOMContentLoaded") ready.push(fn); };
  let options = null;
  sandbox.FullCalendar = {
    Calendar: function (el, opts) {
      options = opts;
      this.render = () => {};
    },
  };
  sandbox.window = sandbox;
  sandbox.window.innerWidth = 1280;
  sandbox.requestAnimationFrame = () => 0;
  sandbox.performance = { now: () => 0 };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(FILTERS_JS, "utf8"), sandbox, { filename: FILTERS_JS });
  vm.runInContext(fs.readFileSync(APP_JS, "utf8"), sandbox, { filename: APP_JS });
  // The second listener is the one that builds the calendar; the first restores the
  // palette and needs design.js, which is not under test here.
  ready[ready.length - 1]();
  return options.eventContent;
}

const eventContent = loadEventContent();

function render(viewType, extendedProps) {
  return eventContent({
    view: { type: viewType },
    event: {
      id: "7",
      title: "Slow Teeth",
      extendedProps: { venue_name: "Stanczyks", venue_color: "#123456", ...extendedProps },
    },
  }).html;
}

test("list view shows the support line between title and venue", () => {
  const html = render("listUpcoming", { support_artists: "w/ Gray Young, Delver" });
  const title = html.indexOf('class="ev-title"');
  const support = html.indexOf('<span class="ev-support">Gray Young, Delver</span>');
  const venue = html.indexOf('class="ev-venue"');
  assert.ok(title !== -1 && support !== -1 && venue !== -1, html);
  assert.ok(title < support && support < venue, "order is title, support, venue");
});

test("list view escapes the support line", () => {
  const html = render("listUpcoming", { support_artists: "<b>Delver</b> & friends" });
  assert.ok(html.includes('<span class="ev-support">&lt;b&gt;Delver&lt;/b&gt; &amp; friends</span>'), html);
  assert.ok(!html.includes("<b>"));
});

test("list view without support acts has no empty support element", () => {
  for (const value of [null, undefined, "", "  "]) {
    assert.ok(!render("listUpcoming", { support_artists: value }).includes("ev-support"));
  }
});

test("list view leaves out The Pinhook's support line", () => {
  const html = render("listUpcoming", { venue_slug: "the-pinhook", venue_name: "The Pinhook", support_artists: "Loud math rock" });
  assert.ok(!html.includes("ev-support"));
  assert.ok(!html.includes("math rock"));
});

test("month tiles are unchanged: no support line", () => {
  const withSupport = render("dayGridMonth", { support_artists: "w/ Gray Young, Delver" });
  const without = render("dayGridMonth", { support_artists: null });
  assert.ok(!withSupport.includes("ev-support"));
  assert.ok(!withSupport.includes("Gray Young"));
  assert.equal(withSupport, without);
});
