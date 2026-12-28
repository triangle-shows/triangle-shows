// Tests for multi-select on the admin dashboard (#135).
//
// The dashboard's JS lives inside a Python string (ADMIN_HTML in backend/app/admin_ui.py),
// served only through the auth-guarded /admin route. It is extracted from that file here
// and run in a vm context with a small fake DOM: enough elements for the selection code
// to read and write, and a tbody whose checkboxes are parsed back out of the HTML the
// dashboard renders, so the tests drive the same markup a browser would.
//
// What is under test is the guarantee the owner asked for: a bulk mark only ever reaches
// rows the admin can see listed — never one a filter has hidden, never a row hidden as a
// duplicate — and it goes out as one request.
//
// Run with: node --test frontend/tests/admin_select.test.js

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PY = fs.readFileSync(path.join(__dirname, "../../backend/app/admin_ui.py"), "utf8");
const ADMIN = PY.slice(PY.indexOf('ADMIN_HTML = """'));
// Python processes escapes in the (non-raw) string literal before the browser ever sees
// it: a doubled backslash-n in the source reaches the page as the two characters \n, but a
// single one reaches it as a real newline, which breaks a JS string literal. Apply the
// escapes Python would, so a slip of that kind fails here rather than leaving the
// dashboard blank. Unknown escapes keep their backslash, as they do in Python.
const PY_ESCAPES = { "\\": "\\", n: "\n", t: "\t", "'": "'", '"': '"', "\n": "" };
const pyUnescape = (s) => s.replace(/\\([\s\S])/g, (m, c) => (c in PY_ESCAPES ? PY_ESCAPES[c] : m));
const SCRIPT = pyUnescape(ADMIN.slice(ADMIN.indexOf("<script>") + 8, ADMIN.indexOf("</script>")));

function element(id) {
  const classes = new Set();
  return {
    id,
    textContent: "",
    innerHTML: "",
    checked: false,
    indeterminate: false,
    disabled: false,
    value: "",
    classList: {
      toggle(c, on) {
        const want = on === undefined ? !classes.has(c) : on;
        if (want) classes.add(c); else classes.delete(c);
      },
      contains: (c) => classes.has(c),
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
    },
    setAttribute() {},
    addEventListener() {},
  };
}

// Checkbox stubs parsed from the tbody HTML, rebuilt whenever that HTML changes.
function rowBoxes(tbody) {
  if (tbody._boxesFor === tbody.innerHTML) return tbody._boxes;
  const boxes = [];
  const re = /<input type="checkbox" class="rowsel" data-key="([^"]+)" data-ids="([^"]+)"( checked)?/g;
  let m;
  while ((m = re.exec(tbody.innerHTML))) {
    const row = element("tr");
    const box = element("box");
    box.dataset = { key: m[1], ids: m[2] };
    box.checked = !!m[3];
    box.closest = () => row;
    box.row = row;
    boxes.push(box);
  }
  tbody._boxesFor = tbody.innerHTML;
  tbody._boxes = boxes;
  return boxes;
}

function loadDashboard({ fetchImpl, confirmImpl } = {}) {
  const els = {};
  const get = (sel) => {
    const id = sel.replace(/^#/, "");
    if (!els[id]) els[id] = element(id);
    return els[id];
  };
  const requests = [];
  const sandbox = {
    document: {
      addEventListener() {},
      querySelector: get,
      querySelectorAll: (sel) => (sel === "#tbody input.rowsel" ? rowBoxes(get("#tbody")) : []),
    },
    location: {},
    confirm: confirmImpl || (() => true),
    fetch: async (url, opts) => {
      requests.push({ url, opts });
      return fetchImpl ? fetchImpl(url, opts) : { ok: true, status: 200, json: async () => ({}) };
    },
    URLSearchParams,
    setTimeout,
    clearTimeout,
    console,
  };
  vm.createContext(sandbox);
  vm.runInContext(SCRIPT, sandbox);
  // `const`/`let` bindings are not properties of the context, so expose the ones the tests
  // need through a second script evaluated in the same context.
  const api = vm.runInContext("({ selected, render, selClick, toggleSelectAll, bulkMark, " +
                              "rangeBetween, toggleGroup, get SELECTABLE() { return SELECTABLE; } })",
                              sandbox);
  return { api, els: get, requests, sandbox };
}

let nextId = 1;
function ev(over = {}) {
  const id = over.id || nextId++;
  return Object.assign({
    id, name: "Show " + id, artist: null, date: "2026-10-01", venue_name: "Cat's Cradle",
    venue_slug: "cats-cradle", is_live_music: false, is_manual_override: false,
    classification_reason: "keyword", is_approved: false, is_manually_created: false,
    duplicate_of_id: null, duplicate_of_name: null, hidden_duplicate_count: 0,
    series_key: "show " + id, series_size: 1, series_override_id: null,
  }, over);
}

function click(box, { shift = false, on } = {}) {
  box.checked = on === undefined ? !box.checked : on;
  return { target: box, shiftKey: shift };
}

const boxes = (d) => d.sandbox.document.querySelectorAll("#tbody input.rowsel");
const sel = (d) => Array.from(d.api.selected).sort((a, b) => a - b);

test("changing the filter drops rows it hides from the selection", () => {
  const d = loadDashboard();
  const a = ev({ id: 1 }), b = ev({ id: 2 }), c = ev({ id: 3 });
  d.api.render([a, b, c], 3, 3, 0);
  d.api.toggleSelectAll();
  assert.deepEqual(sel(d), [1, 2, 3]);

  // A new filter or search returns only one of them.
  d.api.render([b], 1, 1, 0);
  assert.deepEqual(sel(d), [2]);
  assert.equal(d.els("#bulkCount").textContent, "1 selected");

  // And they do not come back when the filter widens again.
  d.api.render([a, b, c], 3, 3, 0);
  assert.deepEqual(sel(d), [2]);
});

test("rows hidden as duplicates get no checkbox and are left out of select all", () => {
  const d = loadDashboard();
  const shown = ev({ id: 10 });
  const hidden = ev({ id: 11, duplicate_of_id: 10, duplicate_of_name: "Show 10" });
  d.api.render([shown, hidden], 2, 2, 0);

  assert.deepEqual(boxes(d).map((b) => b.dataset.key), ["e10"]);
  d.api.toggleSelectAll();
  assert.deepEqual(sel(d), [10]);
  assert.equal(d.els("#selAll").checked, true);
});

test("select all toggles everything listed, collapsed series dates included", () => {
  const d = loadDashboard();
  const series = [1, 2, 3].map((i) => ev({ id: 20 + i, name: "Trivia", series_key: "trivia",
                                          date: "2026-10-0" + i }));
  const single = ev({ id: 30 });
  d.api.render(series.concat([single]), 4, 4, 0);

  // One box for the collapsed group, one for the single row.
  assert.deepEqual(boxes(d).map((b) => b.dataset.ids), ["21,22,23", "30"]);

  d.api.toggleSelectAll();
  assert.deepEqual(sel(d), [21, 22, 23, 30]);
  assert.equal(d.els("#bulkBar").classList.contains("hidden"), false);

  d.api.toggleSelectAll();
  assert.deepEqual(sel(d), []);
  assert.equal(d.els("#bulkBar").classList.contains("hidden"), true);
});

test("a group box is indeterminate when only some of its dates are selected", () => {
  const d = loadDashboard();
  const series = [1, 2].map((i) => ev({ id: 40 + i, name: "Karaoke", series_key: "karaoke" }));
  d.api.render(series, 2, 2, 0);
  d.api.toggleGroup(0);  // expand: group box, then one box per date

  const [group, first] = boxes(d);
  assert.equal(group.dataset.key, "g0");
  d.api.selClick(click(first));
  const [groupAfter] = boxes(d);
  assert.deepEqual(sel(d), [41]);
  assert.equal(groupAfter.indeterminate, true);
  assert.equal(groupAfter.checked, false);
  assert.equal(d.els("#selAll").indeterminate, true);
});

test("shift-click selects the range between the last box clicked and this one", () => {
  const d = loadDashboard();
  const rows = [1, 2, 3, 4, 5].map((i) => ev({ id: 50 + i }));
  d.api.render(rows, 5, 5, 0);
  let bs = boxes(d);

  d.api.selClick(click(bs[1]));                  // 52
  d.api.selClick(click(bs[3], { shift: true })); // 52..54
  assert.deepEqual(sel(d), [52, 53, 54]);

  // A shift-click that unticks clears the range the same way.
  bs = boxes(d);
  d.api.selClick(click(bs[2], { on: false }));   // anchor 53, now off
  d.api.selClick(click(bs[4], { shift: true, on: false })); // 53..55 off
  assert.deepEqual(sel(d), [52]);
});

test("a stale anchor never widens a range", () => {
  const d = loadDashboard();
  // Spread into this realm's arrays: deepStrictEqual compares prototypes, and the vm
  // context has its own Array.
  assert.deepEqual([...d.api.rangeBetween(["e1", "e2", "e3"], "e9", "e3")], ["e3"]);
  assert.deepEqual([...d.api.rangeBetween(["e1", "e2", "e3"], "e3", "e1")], ["e1", "e2", "e3"]);
});

test("a bulk mark is one request carrying only the selected, listed ids", async () => {
  const d = loadDashboard({
    fetchImpl: async (url) => url.includes("bulk-override")
      ? { ok: true, status: 200, json: async () => ({ ok: true, updated: [61, 63], missing: [] }) }
      : { ok: true, status: 200, json: async () => ({ events: [], count: 0, total: 0, approved_hidden: 0 }) },
  });
  const rows = [1, 2, 3].map((i) => ev({ id: 60 + i }));
  d.api.render(rows, 3, 3, 0);
  const bs = boxes(d);
  d.api.selClick(click(bs[0]));
  d.api.selClick(click(bs[2]));

  await d.api.bulkMark(true);

  const bulk = d.requests.filter((r) => r.url.includes("bulk-override"));
  assert.equal(bulk.length, 1);
  assert.equal(bulk[0].url, "/admin/api/events/bulk-override");
  assert.equal(bulk[0].opts.method, "POST");
  assert.equal(bulk[0].opts.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(bulk[0].opts.body), { event_ids: [61, 63], is_live_music: true });
  assert.deepEqual(sel(d), [], "the selection clears once the server accepts it");
  assert.match(d.els("#ok").textContent, /Marked 2 events live/);
});

test("skipped ids are reported back to the admin", async () => {
  const d = loadDashboard({
    fetchImpl: async () => ({ ok: true, status: 200,
      json: async () => ({ ok: true, updated: [71], missing: [72], events: [], count: 0, total: 0 }) }),
  });
  d.api.render([ev({ id: 71 }), ev({ id: 72 })], 2, 2, 0);
  d.api.toggleSelectAll();

  await d.api.bulkMark(false);

  assert.match(d.els("#ok").textContent, /Marked 1 event non-live\. 1 no longer existed .* was skipped/);
});

test("a failed request keeps the selection and shows the error", async () => {
  const d = loadDashboard({
    fetchImpl: async () => ({ ok: false, status: 500, json: async () => ({ detail: "boom" }) }),
  });
  d.api.render([ev({ id: 81 })], 1, 1, 0);
  d.api.toggleSelectAll();

  await d.api.bulkMark(true);

  assert.deepEqual(sel(d), [81]);
  assert.equal(d.els("#err").textContent, "boom");
  assert.equal(d.els("#bulkLive").disabled, false, "the buttons come back for a retry");
});

test("declining the confirmation sends nothing", async () => {
  const d = loadDashboard({ confirmImpl: () => false });
  d.api.render([ev({ id: 91 })], 1, 1, 0);
  d.api.toggleSelectAll();

  await d.api.bulkMark(true);

  assert.equal(d.requests.length, 0);
  assert.deepEqual(sel(d), [91]);
});
