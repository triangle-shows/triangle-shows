// Tests that the admin's partner API keys tab (#62) escapes every server-supplied field.
//
// Partner name, contact and note are typed by an admin, and the "made by" / "revoked by"
// identities come from Cloudflare Access, but all of them end up in innerHTML. A missing
// esc() on any one of them would let a value run as markup in the admin's browser. Each
// field gets its own hostile value below, one at a time, so removing esc() from any single
// field fails a test rather than being masked by another field's escaping.
//
// The dashboard's JS is extracted from ADMIN_HTML in backend/app/admin_ui.py the same way
// admin_select.test.js does it, and run in a vm context with a minimal fake DOM.
//
// Run with: node --test frontend/tests/admin_keys.test.js

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PY = fs.readFileSync(path.join(__dirname, "../../backend/app/admin_ui.py"), "utf8");
const ADMIN = PY.slice(PY.indexOf('ADMIN_HTML = """'));
const PY_ESCAPES = { "\\": "\\", n: "\n", t: "\t", "'": "'", '"': '"', "\n": "" };
const pyUnescape = (s) => s.replace(/\\([\s\S])/g, (m, c) => (c in PY_ESCAPES ? PY_ESCAPES[c] : m));
const SCRIPT = pyUnescape(ADMIN.slice(ADMIN.indexOf("<script>") + 8, ADMIN.indexOf("</script>")));

function element(id) {
  const classes = new Set();
  return {
    id, textContent: "", innerHTML: "", value: "",
    classList: {
      toggle(c, on) { if (on === undefined ? !classes.has(c) : on) classes.add(c); else classes.delete(c); },
      contains: (c) => classes.has(c),
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
    },
    setAttribute() {},
    addEventListener() {},
  };
}

function loadDashboard() {
  const els = {};
  const get = (sel) => {
    const id = sel.replace(/^#/, "");
    if (!els[id]) els[id] = element(id);
    return els[id];
  };
  const sandbox = {
    document: { addEventListener() {}, querySelector: get, querySelectorAll: () => [] },
    location: {},
    confirm: () => true,
    fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
    URLSearchParams, setTimeout, clearTimeout, console,
  };
  vm.createContext(sandbox);
  vm.runInContext(SCRIPT, sandbox);
  return { sandbox, els: get };
}

const HOSTILE = '"><img src=x onerror=alert(1)>';

function key(over = {}) {
  return Object.assign({
    id: 7, partner_name: "Partner", contact: "a@example.org", note: "a note", prefix: "tsk_Ab12Cd",
    daily_limit: 5000, minute_limit: 60, created_at: "2026-12-27T12:00:00", created_by: "owner@example.org",
    revoked_at: null, revoked_by: null, requests_today: 0, requests_30_days: 0, last_used_at: null,
  }, over);
}

function assertInert(html, field) {
  assert.ok(!html.includes("<img"), `${field} reached the page as markup: ${html}`);
  assert.ok(html.includes("&lt;img"), `${field} was not shown at all, so the test proves nothing`);
}

const LIVE_FIELDS = ["partner_name", "contact", "note", "prefix", "created_by"];

for (const field of LIVE_FIELDS) {
  test(`key table escapes ${field} on a live key`, () => {
    const d = loadDashboard();
    assertInert(d.sandbox.keyRow(key({ [field]: HOSTILE })), field);
  });
}

test("key table escapes revoked_by on a revoked key", () => {
  const d = loadDashboard();
  const html = d.sandbox.keyRow(key({ revoked_at: "2026-12-27T13:00:00", revoked_by: HOSTILE }));
  assertInert(html, "revoked_by");
});

test("the revoke button's arguments cannot break out of the onclick attribute", () => {
  const d = loadDashboard();
  for (const name of [HOSTILE, "');alert(1)//", '\\");alert(1)//', "&quot;);alert(1)//"]) {
    const html = d.sandbox.keyRow(key({ partner_name: name }));
    const attr = html.match(/onclick="(revokeKey\([^"]*\))"/);
    assert.ok(attr, `revoke onclick attribute was broken open by ${name}: ${html}`);
    // What the browser would run once it decodes the attribute: the exact name, as a string.
    const decoded = attr[1].replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
    let received = null;
    vm.runInNewContext(decoded, { revokeKey: (id, n) => { received = n; } });
    assert.equal(received, name);
  }
});

for (const field of ["partner_name", "key"]) {
  test(`new-key box escapes ${field}`, () => {
    const d = loadDashboard();
    d.sandbox.showNewKey(key({ key: "tsk_" + "x".repeat(43), [field]: HOSTILE }));
    assertInert(d.els("#newKey").innerHTML, field);
  });
}

test("the new-key box shows the key itself, once", () => {
  const d = loadDashboard();
  const value = "tsk_" + "Q".repeat(43);
  d.sandbox.showNewKey(key({ key: value }));
  assert.equal(d.els("#newKey").innerHTML.split(value).length - 1, 1);
  d.sandbox.clearNewKey();
  assert.equal(d.els("#newKey").innerHTML, "");
});
