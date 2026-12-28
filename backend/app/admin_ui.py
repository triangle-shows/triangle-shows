"""
Static HTML/JS for the admin subsite, served by app.api.admin.

Role: Two self-contained pages — a login screen and the moderation dashboard —
returned as strings by the admin routes. Kept out of the public `frontend/` static
mount so the dashboard is only reachable through the auth-guarded route. All data
is loaded from the guarded /admin/api/* endpoints via fetch; these strings contain
no secrets. Plain triple-quoted strings (NOT f-strings) so JS `${}`/`{}` are literal.
"""

# --- Login page ---

LOGIN_HTML = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>admin · triangle-shows</title>
<style>
  /* Deliberately green, not the public site's amber (--accent in frontend/css/styles.css),
     so the admin surface is visually distinct from the live site at a glance. */
  :root { color-scheme: dark; --accent:#4fae7a; }
  body { margin:0; min-height:100vh; display:grid; place-items:center;
         background:#0e0e10; color:#e8e6e3; font-family:'Space Mono',ui-monospace,monospace; }
  .box { width:min(90vw,340px); border:1px solid #2a2a2e; padding:1.6rem; border-radius:2px; }
  h1 { font-size:0.95rem; letter-spacing:0.08em; text-transform:uppercase; color:var(--accent); margin:0 0 1.2rem; }
  input, button { width:100%; font-family:inherit; font-size:0.85rem; padding:0.55rem 0.6rem;
                  box-sizing:border-box; border-radius:2px; }
  input { background:#17171a; border:1px solid #2a2a2e; color:#e8e6e3; margin-bottom:0.7rem; }
  input:focus { outline:none; border-color:var(--accent); }
  button { background:var(--accent); border:1px solid var(--accent); color:#0e0e10; cursor:pointer; font-weight:700; }
  button:hover { filter:brightness(1.1); }
  .err { color:#e0625f; font-size:0.75rem; min-height:1em; margin:0.7rem 0 0; }
</style>
</head><body>
  <div class="box">
    <h1>triangle-shows admin</h1>
    <form id="f">
      <input type="password" id="pw" placeholder="password" autocomplete="current-password" autofocus>
      <button type="submit">log in</button>
    </form>
    <p id="err" class="err"></p>
  </div>
<script>
  const f = document.getElementById('f'), err = document.getElementById('err');
  f.addEventListener('submit', async (e) => {
    e.preventDefault();
    err.textContent = '';
    try {
      const r = await fetch('/admin/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: document.getElementById('pw').value }),
      });
      if (r.ok) { location.href = '/admin'; }
      else { err.textContent = 'invalid password'; }
    } catch (_) { err.textContent = 'something went wrong'; }
  });
</script>
</body></html>
"""


# --- Dashboard page ---

ADMIN_HTML = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>admin · triangle-shows</title>
<style>
  /* Deliberately green, not the public site's amber (--accent in frontend/css/styles.css),
     so the admin surface is visually distinct from the live site at a glance. */
  :root { color-scheme: dark; --accent:#4fae7a; }
  * { box-sizing:border-box; }
  body { margin:0; background:#0e0e10; color:#e8e6e3;
         font-family:'Space Mono',ui-monospace,monospace; font-size:0.82rem; }
  header { display:flex; align-items:center; gap:1rem; padding:0.8rem 1.1rem;
           border-bottom:1px solid #2a2a2e; position:sticky; top:0; background:#0e0e10; z-index:2; }
  header h1 { font-size:0.9rem; letter-spacing:0.08em; text-transform:uppercase; color:var(--accent); margin:0; }
  header .sp { flex:1; }
  a { color:var(--accent); }
  main { padding:1.1rem; max-width:1100px; margin:0 auto; }
  .controls { display:flex; flex-wrap:wrap; gap:0.5rem; align-items:center; margin-bottom:1rem; }
  .fbtn, button.link { font-family:inherit; font-size:0.72rem; text-transform:uppercase; letter-spacing:0.06em;
          padding:0.3rem 0.6rem; border:1px solid #3a3a3e; background:transparent; color:#a8a6a3;
          cursor:pointer; border-radius:2px; }
  .fbtn.on, button.link.on { background:var(--accent); border-color:var(--accent); color:#0e0e10; font-weight:700; }
  button.link.on::after { content:' ×'; }
  #search { flex:1; min-width:160px; font-family:inherit; font-size:0.8rem; padding:0.35rem 0.6rem;
            background:#17171a; border:1px solid #2a2a2e; color:#e8e6e3; border-radius:2px; }
  #count { color:#8a8a8e; font-size:0.72rem; margin-left:auto; }
  table { width:100%; border-collapse:collapse; }
  th, td { text-align:left; padding:0.5rem 0.5rem; border-bottom:1px solid #1e1e22; vertical-align:top; }
  th { color:#8a8a8e; font-size:0.66rem; text-transform:uppercase; letter-spacing:0.08em; }
  td .sub { color:#8a8a8e; font-size:0.72rem; margin-top:0.15rem; }
  .b { display:inline-block; padding:0.05rem 0.4rem; border-radius:2px; font-size:0.68rem; font-weight:700; text-transform:uppercase; }
  .b.live { background:#1f3d2a; color:#7fd69a; }
  .b.nonlive { background:#3d2020; color:#e08a88; }
  .b.manual { background:#3a2f12; color:#e0b45f; }
  .b.mixed { background:#2a2a3d; color:#9a9ad6; }
  .reason { color:#8a8a8e; font-size:0.7rem; }
  tr.grow { cursor:pointer; }
  tr.grow:hover > td { background:#17171a; }
  tr.grow td:first-child { color:#c8c6c3; }
  .caret { display:inline-block; width:1em; color:var(--accent); }
  .gcount { color:#8a8a8e; font-size:0.72rem; }
  .divider { width:1px; align-self:stretch; background:#2a2a2e; margin:0 0.2rem; }
  .warn { color:#e0b45f; }
  tr.erow { cursor:pointer; }
  tr.erow:hover > td { background:#17171a; }
  tr.eopen > td { background:#17171a; }
  tr.detail > td { background:#141417; border-bottom:1px solid #1e1e22; padding-top:0.4rem; }
  tr.detail .dk { color:#8a8a8e; text-transform:uppercase; font-size:0.64rem; letter-spacing:0.06em; margin-right:0.4rem; }
  tr.detail .desc { color:#c8c6c3; margin:0.35rem 0; max-width:60ch; line-height:1.45; }
  tr.detail div { margin:0.12rem 0; }
  td.actions button.ok { border-color:#2f5c40; color:#7fd69a; }
  #help { background:#17171a; border:1px solid #2a2a2e; border-radius:2px;
          padding:0.4rem 1rem 1rem; margin-top:1rem; max-width:76ch; }
  #help h2 { font-size:0.72rem; text-transform:uppercase; letter-spacing:0.08em;
             color:var(--accent); margin:1.1rem 0 0.3rem; }
  #help p { color:#b8b6b3; line-height:1.55; margin:0.4rem 0; }
  #help b { color:#e8e6e3; }
  tr.child > td { border-bottom:1px solid #1a1a1e; }
  tr.child td:first-child { padding-left:1.6rem; color:#8a8a8e; }
  tr.child > td:first-child { border-left:2px solid #2a2a2e; }
  td.actions { white-space:nowrap; }
  td.actions button { font-family:inherit; font-size:0.68rem; margin:0.1rem 0.15rem 0.1rem 0; padding:0.22rem 0.45rem;
          border:1px solid #3a3a3e; background:transparent; color:#c8c6c3; cursor:pointer; border-radius:2px; }
  td.actions button:hover { border-color:var(--accent); color:var(--accent); }
  .series { color:#8a8a8e; }
  .empty { color:#8a8a8e; text-align:center; padding:1.5rem; }
  #rules { white-space:pre-wrap; background:#17171a; border:1px solid #2a2a2e; padding:0.8rem;
           border-radius:2px; font-size:0.72rem; margin-top:1rem; color:#b8b6b3; }
  .hidden { display:none; }
  /* --- Duplicate review (#63) --- */
  /* text-transform:none, unlike every other badge. This is the only badge whose text
     contains user data — the surviving listing's name — and act names are often
     deliberately cased ("MF DOOM", "girl in red", "SOPHIE"). Uppercasing them throws that
     away and reads as shouting. The badge keeps its pill and colour, so the inconsistency
     is a casing difference in exchange for not mangling a band's name. */
  .b.dupe { background:#3d2033; color:#e08ac8; text-transform:none; }
  /* One card per candidate cluster. A card rather than more table rows because the unit
     of decision is the cluster, not the row: the admin picks a winner from a small set,
     and a bordered group makes the boundary of that choice unambiguous. */
  .cluster { border:1px solid #2a2a2e; border-radius:2px; margin-bottom:0.7rem; background:#141417; }
  .cluster > .chead { display:flex; align-items:baseline; gap:0.6rem; flex-wrap:wrap;
           padding:0.5rem 0.7rem; border-bottom:1px solid #1e1e22; }
  .cluster > .chead .cv { color:#e8e6e3; font-weight:700; }
  .cluster > .chead .cd { color:#a8a6a3; }
  .cluster > .chead .sp { flex:1; }
  .score { color:#8a8a8e; font-size:0.68rem; text-transform:uppercase; letter-spacing:0.06em; }
  .crow { display:flex; align-items:baseline; gap:0.6rem; flex-wrap:wrap; padding:0.45rem 0.7rem;
          border-bottom:1px solid #1a1a1e; }
  .crow:last-child { border-bottom:none; }
  .crow .ct { flex:1; min-width:12rem; color:#e8e6e3; }
  .crow .cm { color:#8a8a8e; font-size:0.72rem; }
  .crow button { font-family:inherit; font-size:0.68rem; padding:0.22rem 0.5rem;
          border:1px solid #3a3a3e; background:transparent; color:#c8c6c3; cursor:pointer; border-radius:2px; }
  .crow button.keep { border-color:#2f5c40; color:#7fd69a; }
  .crow button.keep:hover { background:#1f3d2a; }
  .crow button:hover { border-color:var(--accent); color:var(--accent); }
  /* A hidden row is indented under the cluster and dimmed, so "hidden from the public
     calendar" reads visually rather than needing the badge to be parsed. */
  .crow.hiddenrow { padding-left:1.7rem; border-left:2px solid #3d2033; background:#121215; }
  .crow.hiddenrow .ct { color:#8a8a8e; }
  #dupes .empty { border:1px solid #2a2a2e; border-radius:2px; background:#141417; }
  #err { color:#e0625f; font-size:0.75rem; margin:0 0 0.7rem; min-height:1em; }
  #ok { color:#7fd69a; font-size:0.75rem; margin:0 0 0.7rem; min-height:1em; }
  /* --- Partner API keys (#62) --- */
  #keys { border:1px solid #2a2a2e; border-radius:2px; background:#141417; padding:1rem; }
  #keys h2 { font-size:0.72rem; text-transform:uppercase; letter-spacing:0.08em;
             color:var(--accent); margin:0 0 0.2rem; }
  #keys .hint { color:#8a8a8e; font-size:0.72rem; line-height:1.5; margin:0 0 0.9rem; max-width:76ch; }
  #keys form { max-width:68ch; margin-bottom:1.2rem; }
  #keys .actions { margin-top:0.8rem; }
  #keys button.go { font-family:inherit; font-size:0.75rem; text-transform:uppercase;
     letter-spacing:0.06em; padding:0.4rem 0.9rem; border:1px solid var(--accent);
     background:var(--accent); color:#0e0e10; font-weight:700; cursor:pointer; border-radius:2px; }
  #keys button.go:disabled { opacity:0.5; cursor:default; }
  /* The one time a key is visible. Loud on purpose: it cannot be shown again. */
  #newKey { border:1px solid var(--accent); background:#15201a; border-radius:2px;
            padding:0.8rem; margin:0 0 1.2rem; max-width:76ch; }
  #newKey.hidden { display:none; }
  #newKey .kv { display:flex; gap:0.5rem; align-items:center; margin:0.5rem 0; }
  #newKey code { flex:1; background:#0e0e10; border:1px solid #2a2a2e; padding:0.45rem 0.55rem;
                 color:#e8e6e3; font-size:0.8rem; word-break:break-all; user-select:all; }
  #newKey p { margin:0.3rem 0; color:#c8c6c3; line-height:1.5; }
  #newKey .warn { font-weight:700; }
  #newKey p code { background:none; border:none; padding:0; color:var(--accent); word-break:normal; white-space:nowrap; }
  #keyTable td.num { text-align:right; white-space:nowrap; }
  #keyTable tr.revoked td { color:#6a6a6e; }
  #keyTable code { color:#c8c6c3; }
  .b.revoked { background:#2a2a2e; color:#8a8a8e; }
  .b.active { background:#1f3d2a; color:#7fd69a; }
  #keyTable td.actions input { width:5.5rem; font-family:inherit; font-size:0.72rem; padding:0.2rem 0.3rem;
      background:#17171a; border:1px solid #2a2a2e; color:#e8e6e3; border-radius:2px; }
  /* --- Manual event entry --- */
  #add { border:1px solid #2a2a2e; border-radius:2px; background:#141417; padding:1rem; max-width:68ch; }
  #add h2 { font-size:0.72rem; text-transform:uppercase; letter-spacing:0.08em;
            color:var(--accent); margin:0 0 0.2rem; }
  #add .hint { color:#8a8a8e; font-size:0.72rem; line-height:1.5; margin:0 0 0.9rem; }
  /* Two columns on a roomy screen, one when narrow. A date and a time sitting side by
     side is the pairing that actually helps; everything else just wants to be scannable. */
  .grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(15rem, 1fr)); gap:0.6rem 0.9rem; }
  .f { display:flex; flex-direction:column; gap:0.2rem; }
  .f.wide { grid-column:1 / -1; }
  .f label { color:#a8a6a3; font-size:0.68rem; text-transform:uppercase; letter-spacing:0.06em; }
  .f label .req { color:var(--accent); }
  .f input, .f select, .f textarea {
     font-family:inherit; font-size:0.8rem; padding:0.35rem 0.5rem; border-radius:2px;
     background:#17171a; border:1px solid #2a2a2e; color:#e8e6e3; }
  .f input:focus, .f select:focus, .f textarea:focus { outline:none; border-color:var(--accent); }
  .f textarea { resize:vertical; min-height:3.4rem; }
  .f .note { color:#8a8a8e; font-size:0.66rem; }
  .f.check { flex-direction:row; align-items:center; gap:0.45rem; }
  .f.check input { width:auto; }
  .f.check label { text-transform:none; letter-spacing:0; font-size:0.75rem; color:#c8c6c3; }
  /* The new-promoter fields sit inside the same form, revealed by the venue dropdown,
     rather than in a separate dialog — creating the promoter and creating its first event
     is one intention, and a modal would make it two. */
  #newVenue { grid-column:1 / -1; border-left:2px solid var(--accent); padding-left:0.8rem;
              margin:0.2rem 0; display:grid; grid-template-columns:repeat(auto-fit, minmax(13rem, 1fr));
              gap:0.6rem 0.9rem; }
  /* Required because the rule above sets `display` from an id selector. `.hidden` is a
     single class (specificity 0-1-0) and loses to `#newVenue` (1-0-0), so toggling the
     class did nothing and the new-promoter fields were permanently visible. This is the
     only id rule in the file that sets display; every other .hidden target leaves it
     unset, which is why the pattern works everywhere else. */
  #newVenue.hidden { display:none; }
  #add .actions { margin-top:1rem; display:flex; gap:0.6rem; align-items:center; }
  #add button.go { font-family:inherit; font-size:0.75rem; text-transform:uppercase;
     letter-spacing:0.06em; padding:0.4rem 0.9rem; border:1px solid var(--accent);
     background:var(--accent); color:#0e0e10; font-weight:700; cursor:pointer; border-radius:2px; }
  #add button.go:hover { filter:brightness(1.1); }
  #add button.go:disabled { opacity:0.5; cursor:default; filter:none; }
  /* Delete is the only control here that destroys rather than hides, so it is the only one
     coloured as a warning. Muted rather than a solid red fill: it sits in a row of ordinary
     actions and should read as "careful", not as the primary thing to press. */
  button.danger { border-color:#5c2f2f !important; color:#e08a88 !important; }
  button.danger:hover:not(:disabled) { border-color:#e0625f !important; color:#e0625f !important;
                                       background:#2a1616 !important; }
  button.danger:disabled { opacity:0.45; cursor:default; }
  #venueList { margin-top:1.6rem; border-top:1px solid #2a2a2e; padding-top:0.6rem; }
  .vrow { display:flex; align-items:center; gap:0.6rem; padding:0.35rem 0;
          border-bottom:1px solid #1a1a1e; }
  .vrow:last-child { border-bottom:none; }
  /* A row mid-edit. Bordered and inset so it reads as the row having opened rather
     than as a form that appeared next to it. */
  .vedit { border:1px solid var(--accent, #7fb069); border-radius:4px;
           padding:0.7rem; margin:0.4rem 0; }
  .vedit .actions { margin-top:0.6rem; }
  .vrow .sw { width:0.8rem; height:0.8rem; border-radius:2px; flex:none; }
  .vrow .vn { color:#e8e6e3; flex:1; }
  .vrow .cm { color:#8a8a8e; font-size:0.72rem; }
  .vrow button { font-family:inherit; font-size:0.68rem; padding:0.22rem 0.5rem;
          border:1px solid #3a3a3e; background:transparent; color:#c8c6c3; cursor:pointer;
          border-radius:2px; }
  /* --- Proposed shows from /new-shows-form --- */
  /* Blue, distinct from the amber "manual" badge: pending means "not on the calendar
     yet", which is the one thing about these rows an admin must not misread. */
  .b.pending { background:#1f2d3d; color:#8ab8e0; }
  .vrow.pend { flex-wrap:wrap; border-left:2px solid #2f4a63; padding-left:0.5rem; }
  .vrow button.ok { border-color:#2f5c40; color:#7fd69a; }
  .vrow button.ok:hover { background:#1f3d2a; }
  .vedit .who { color:#c8c6c3; }
  .vedit .snv.hidden { display:none; }
  #pendingJump { color:#8ab8e0; }
  /* --- Multi-select (#135) --- */
  /* The checkbox sits in a label that fills its cell, so the hit area is a comfortable
     thumb-sized target on a phone rather than the 13px box itself. */
  th.sel, td.sel { width:2.6rem; padding:0; text-align:center; vertical-align:middle; }
  .selhit { display:flex; align-items:center; justify-content:center;
            min-width:2.6rem; min-height:2.75rem; cursor:pointer; }
  .selhit input { width:1.1rem; height:1.1rem; margin:0; cursor:pointer; accent-color:var(--accent); }
  .selhit input:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  .selhit input:disabled { cursor:default; opacity:0.4; }
  tr.selrow > td { background:#15201a; }
  /* Sticky to the bottom of the viewport, so the actions stay in reach however far down a
     long list the last box was ticked — and in thumb reach on a phone. */
  #bulkBar { position:sticky; bottom:0; z-index:3; display:flex; flex-wrap:wrap; gap:0.5rem;
             align-items:center; margin-top:0.6rem; padding:0.6rem 0.8rem;
             background:#17171a; border:1px solid var(--accent); border-radius:2px;
             box-shadow:0 -6px 18px rgba(0,0,0,0.5); }
  #bulkBar.hidden { display:none; }
  #bulkBar .n { color:#e8e6e3; font-weight:700; }
  #bulkBar .sp { flex:1; }
  #bulkBar button { font-family:inherit; font-size:0.72rem; text-transform:uppercase;
          letter-spacing:0.06em; min-height:2.4rem; padding:0.35rem 0.7rem; border-radius:2px;
          border:1px solid #3a3a3e; background:transparent; color:#c8c6c3; cursor:pointer; }
  #bulkBar button.go { border-color:var(--accent); color:var(--accent); font-weight:700; }
  #bulkBar button:hover:not(:disabled) { border-color:var(--accent); color:var(--accent); }
  #bulkBar button:disabled { opacity:0.5; cursor:default; }
  .sr { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0);
        white-space:nowrap; }
</style>
</head><body>
  <header>
    <h1>triangle-shows admin</h1>
    <button class="link" id="rulesBtn" aria-expanded="false" onclick="showRules()">detection rules</button>
    <button class="link" id="helpBtn" aria-expanded="false" onclick="showHelp()">how this works</button>
    <span class="sp"></span>
    <a href="/admin/logout">log out</a>
  </header>
  <main>
    <div class="controls">
      <button class="fbtn on" data-v="queue" onclick="setView('queue')">review queue</button>
      <button class="fbtn" data-v="duplicates" onclick="setView('duplicates')">duplicates</button>
      <button class="fbtn" data-v="add" onclick="setView('add')">manually add events + venues<span id="pendingTab"></span></button>
      <button class="fbtn" data-v="keys" onclick="setView('keys')">partner API keys</button>
    </div>
    <div class="controls" id="queueControls">
      <button class="fbtn on" data-f="non_live" onclick="setFilter('non_live')">non-live</button>
      <button class="fbtn" data-f="live" onclick="setFilter('live')">live</button>
      <button class="fbtn" data-f="all" onclick="setFilter('all')">all</button>
      <span class="divider"></span>
      <button class="fbtn tog" id="futureBtn" aria-pressed="false" onclick="toggleFuture()">future dates only</button>
      <button class="fbtn tog" id="approvedBtn" aria-pressed="false" onclick="toggleApproved()">show approved</button>
      <input id="search" placeholder="search name / artist...">
      <span id="count"></span>
    </div>
    <div class="controls hidden" id="dupeControls">
      <button class="fbtn tog on" id="dupeFutureBtn" aria-pressed="true" onclick="toggleDupeFuture()">future dates only</button>
      <span id="dupeCount"></span>
    </div>
    <p id="err"></p>
    <p id="ok"></p>
    <pre id="rules" class="hidden"></pre>
    <div id="help" class="hidden">
      <h2>What this page is for</h2>
      <p>Every event is flagged <b>live music</b> or <b>non-live</b>. The public calendar
      uses that flag to let visitors hide karaoke, trivia, DJ nights and the like. This page
      is where wrong guesses get corrected.</p>
      <p>The list is a <b>review queue</b>: it opens on non-live events, because those are
      the ones the detector had to make a judgement call about. Click any row to see its
      description, genre and a link to the venue page — often the only way to settle an
      ambiguous one.</p>

      <h2>The two kinds of correction</h2>
      <p><b>mark live / mark non-live</b> fixes one event. It sets a manual override, which
      survives re-scrapes and reclassification — the detector will never overwrite it.</p>
      <p><b>series live / series non-live</b> creates a standing rule for a repeating event
      at one venue, matched on its name. It applies to every date in the series <i>and to
      future instances that haven't been scraped yet</i>. The number on the button is how
      many events it currently affects. Use this for anything recurring: one rule beats
      twenty corrections.</p>

      <h2>Marking several at once</h2>
      <p>Tick the box at the start of each row, then use <b>mark live</b> or <b>mark
      non-live</b> in the bar that appears at the bottom. It does exactly what pressing that
      button on each row would: every selected event gets its own manual override and is
      approved. It is <i>not</i> a series rule, so only the events you ticked change, and
      future dates aren't covered.</p>
      <p>The box on a collapsed series row selects every date of it in the list. The box in
      the column header selects everything currently listed, collapsed dates included.
      Shift-click a second box to select every row between it and the last one you clicked.
      Changing the filter, search or toggles drops anything no longer listed from the
      selection, so a bulk mark never reaches an event you can't see in the list.
      Rows hidden as duplicates can't be selected.</p>

      <h2>Approving</h2>
      <p><b>approve</b> means "I checked this and the flag is right". It doesn't change the
      flag — it just removes the event from the queue so you can tell reviewed work from
      work you haven't looked at yet. On a collapsed series row it approves every date at
      once.</p>
      <p>An approval applies to <i>that verdict</i>, not the event forever. If something
      later changes the flag — a new series rule, or the detector spotting a recurrence it
      had missed — the approval is dropped and the event comes back to the queue. Marking an
      event live or non-live by hand also approves it, since you've just made the call.</p>

      <h2>Reading the list</h2>
      <p>Repeating events collapse into one row showing a date range and a count; click to
      expand. A collapsed row sits at the series' <i>first</i> date, so the dates in the
      left column aren't a straight timeline — a row near the top may run for months.</p>
      <p><b>mixed</b> means some dates in a series are flagged differently from others,
      usually because one was overridden by hand.</p>
      <p>The list covers the last 30 days as well as everything upcoming, because the
      calendar can be scrolled back. <b>future dates only</b> narrows it; <b>show approved</b>
      brings reviewed events back into view. Neither changes what a series action affects —
      that always reaches every matching event, shown or not.</p>

      <h2>Where the guesses come from</h2>
      <p><b>detection rules</b> lists the automatic criteria: keyword matches, and how many
      repeats at one venue count as a recurring series. Anything auto-flagged shows its
      reason next to the badge.</p>

      <h2>Duplicates</h2>
      <p>The <b>duplicates</b> tab lists every case of one venue having two or more listings
      on one night. That's the only thing it checks — no title matching decides anything,
      because rules that compared titles got this wrong twice, in opposite directions.
      Similarity is used <i>only</i> to sort the list, so the likely duplicates are at the
      top and being wrong about the order costs nothing.</p>
      <p><b>Two different shows on one night is normal</b> — an early and a late set, a
      support show in the back room. Those will appear here and you should leave them. The
      list isn't a to-do list you can empty; it's the set of nights worth a glance.</p>
      <p><b>keep this one</b> is pressed on the listing you want to survive; every other
      listing on that night is then hidden as a duplicate of it. You press the row you're
      keeping, not the ones you're hiding, so there's no way to get the direction
      backwards.</p>
      <p>This <b>hides, it doesn't delete</b>. The hidden row stays in the database,
      recorded as a duplicate of the one you kept. It disappears from the public calendar
      and the subscription feed, but stays visible to you — here, and in the review queue
      with a pink <b>duplicate of "…"</b> badge naming the listing that won. <b>not a
      duplicate</b> brings it straight back.</p>
      <p>Nothing else can strand it, either. If you later delete the listing you kept, the
      hidden ones reappear on the calendar by themselves rather than staying hidden behind
      a row that no longer exists. And the scraper won't undo your decision: a row you've
      hidden is protected from the pass that deletes listings a venue has stopped
      advertising.</p>

      <h2>Proposed shows</h2>
      <p>People on the form's Cloudflare Access policy can propose a show at
      <a href="/new-shows-form">/new-shows-form</a>, at a listed venue or a new one. Nothing
      they send reaches the calendar by itself. Each one waits at the top of the hand-added
      list on the <b>manually add</b> tab, marked <b>pending</b>, with who sent it.</p>
      <p><b>review</b> opens it for correcting first: fix a typo, or, if they proposed a
      "new" venue that's already listed under another name, pick the existing one so you
      don't get a second copy. <b>approve</b> publishes it exactly as if you'd added it by
      hand, creating the new venue too if there is one. <b>reject</b> declines it. Either
      way the person who sent it sees the outcome on the form page.</p>
    </div>
    <table id="queueTable">
      <thead><tr><th class="sel"><label class="selhit"><input type="checkbox" id="selAll"
        onclick="toggleSelectAll()" aria-label="select every event listed"></label></th>
        <th>date</th><th>event</th><th>status</th><th>actions</th></tr></thead>
      <tbody id="tbody"></tbody>
    </table>
    <div id="bulkBar" class="hidden" role="region" aria-label="bulk actions">
      <span class="n" id="bulkCount"></span>
      <button class="go" id="bulkLive" onclick="bulkMark(true)">mark live</button>
      <button class="go" id="bulkNonLive" onclick="bulkMark(false)">mark non-live</button>
      <span class="sp"></span>
      <button id="bulkAll" onclick="toggleSelectAll()">select all</button>
      <button id="bulkClear" onclick="clearSelection()">clear</button>
    </div>
    <span id="selLive" class="sr" aria-live="polite"></span>
    <div id="dupes" class="hidden"></div>
    <div id="add" class="hidden">
      <p id="pendingJump" class="hint hidden"></p>
      <h2>Add an event by hand</h2>
      <p class="hint">For anything no scraper will find — a promoter's show, a festival
      stage, a one-off at a room that doesn't publish listings. It appears on the public
      calendar immediately, and the scraper won't remove it.</p>
      <form id="addForm" onsubmit="submitEvent(event)">
        <div class="grid">
          <div class="f wide">
            <label for="fVenue">venue <span class="req">*</span></label>
            <select id="fVenue" onchange="venueChanged()" required></select>
            <span class="note" id="fVenueNote"></span>
          </div>

          <div id="newVenue" class="hidden">
            <div class="f">
              <label for="nvName">promoter / venue name <span class="req">*</span></label>
              <input id="nvName" type="text" placeholder="e.g. Sharp 9 Gallery">
            </div>
            <div class="f">
              <label for="nvCity">city <span class="req">*</span></label>
              <input id="nvCity" type="text" list="cityList" placeholder="Durham">
              <datalist id="cityList"></datalist>
              <span class="note">the public site groups and filters by this</span>
            </div>
            <div class="f">
              <label for="nvSize">size</label>
              <select id="nvSize">
                <option value="small">small</option>
                <option value="medium">medium</option>
                <option value="large">large</option>
              </select>
            </div>
            <div class="f">
              <label for="nvColor">colour</label>
              <input id="nvColor" type="text" placeholder="chosen for you">
              <span class="note">leave blank to get one no other venue is using</span>
            </div>
          </div>

          <div class="f wide">
            <label for="fName">event name <span class="req">*</span></label>
            <input id="fName" type="text" required placeholder="e.g. Sub Rosa">
          </div>
          <div class="f">
            <label for="fArtist">artist</label>
            <input id="fArtist" type="text">
            <span class="note">shown instead of the event name when set</span>
          </div>
          <div class="f">
            <label for="fSupport">support</label>
            <input id="fSupport" type="text">
          </div>
          <div class="f">
            <label for="fDate">date <span class="req">*</span></label>
            <input id="fDate" type="date" required>
          </div>
          <div class="f">
            <label for="fShow">show time</label>
            <input id="fShow" type="time">
          </div>
          <div class="f">
            <label for="fDoors">doors</label>
            <input id="fDoors" type="time">
          </div>
          <div class="f">
            <label for="fAge">ages</label>
            <input id="fAge" type="text" placeholder="e.g. 18+">
          </div>
          <div class="f">
            <label for="fPriceMin">price from</label>
            <input id="fPriceMin" type="number" min="0" step="1" placeholder="0 for free">
          </div>
          <div class="f">
            <label for="fPriceMax">price to</label>
            <input id="fPriceMax" type="number" min="0" step="1">
          </div>
          <div class="f">
            <label for="fGenre">genre</label>
            <input id="fGenre" type="text">
          </div>
          <div class="f wide">
            <label for="fUrl">ticket link</label>
            <input id="fUrl" type="url" placeholder="https://...">
            <span class="note">dropped if it isn't a working http(s) link</span>
          </div>
          <div class="f wide">
            <label for="fDesc">description</label>
            <textarea id="fDesc"></textarea>
          </div>
          <div class="f check wide">
            <input id="fLive" type="checkbox" checked>
            <label for="fLive">live music — untick for comedy, trivia, a DJ night, a
            club night. Visitors can hide non-live events, and this setting is yours: the
            detector will never overwrite it.</label>
          </div>
        </div>
        <div class="actions">
          <button type="submit" class="go" id="fSubmit">add event</button>
        </div>
      </form>
      <div id="venueList"></div>
      <div id="manualEventList"></div>
    </div>
    <div id="keys" class="hidden">
      <h2>Partner API keys</h2>
      <p class="hint">A key lets a partner read <b>GET /api/events</b> and
      <b>GET /api/events/{id}</b>, which are closed to everyone else. It opens nothing
      else, and nothing on the public site changes. Give keys only to partners you have
      agreed terms with, and hand each one over privately (a 1Password share or a Signal
      message, not a GitHub issue). The partner sends it in an
      <b>Authorization: Bearer</b> header; a key put in a URL is refused.</p>
      <p class="hint">A key is shown <b>once</b>, when you make it. Only a fingerprint is
      stored, so a lost key can't be looked up: revoke it and make a new one. To rotate,
      make a second key for the same partner, let them switch, then revoke the old one.
      Revoking takes effect on their next request. Usage counts are per UTC day and
      include only requests that were let through.</p>
      <div id="newKey" class="hidden" role="alert"></div>
      <form id="keyForm" onsubmit="createKey(event)">
        <div class="grid">
          <div class="f wide">
            <label for="kName">partner <span class="req">*</span></label>
            <input id="kName" type="text" required maxlength="200" placeholder="e.g. Durham Arts Weekly">
          </div>
          <div class="f wide">
            <label for="kContact">contact</label>
            <input id="kContact" type="text" maxlength="320" placeholder="who to reach about this key">
          </div>
          <div class="f">
            <label for="kDaily">requests per day</label>
            <input id="kDaily" type="number" min="1" step="1" value="5000" required>
          </div>
          <div class="f">
            <label for="kMinute">requests per minute</label>
            <input id="kMinute" type="number" min="1" step="1" value="60" required>
            <span class="note">counted on each server, so a partner may briefly get up to twice this</span>
          </div>
          <div class="f wide">
            <label for="kNote">note</label>
            <textarea id="kNote" placeholder="what it's for, what was agreed"></textarea>
          </div>
        </div>
        <div class="actions">
          <button type="submit" class="go" id="kSubmit">make key</button>
        </div>
      </form>
      <table id="keyTable">
        <thead><tr><th>partner</th><th>key</th><th>status</th><th class="num">today</th>
          <th class="num">30 days</th><th>limits</th><th>actions</th></tr></thead>
        <tbody id="keyBody"></tbody>
      </table>
    </div>
  </main>
<script>
  let RULES = null;
  const $ = (s) => document.querySelector(s);
  // dupeFutureOnly defaults true, matching the endpoint: a duplicate is a problem with a
  // specific upcoming night, and past ones are archive debris nobody needs prompting about.
  const state = {
    view: 'queue', filter: 'non_live', search: '', futureOnly: false, showApproved: false,
    dupeFutureOnly: true,
  };

  async function api(path, opts) {
    const r = await fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts));
    if (r.status === 401) { location.href = '/admin/login'; throw new Error('unauth'); }
    if (!r.ok) {
      // Carry the server's `detail` through. The fold endpoints refuse a chain or a
      // self-reference with a sentence explaining which row to use instead, and throwing
      // a bare 'http 400' would discard exactly the part the admin needs to act on.
      let detail = null;
      try { detail = (await r.json()).detail; } catch (_) {}
      const err = new Error(detail || ('http ' + r.status));
      err.detail = detail;
      throw err;
    }
    return r.status === 204 ? null : r.json();
  }

  function esc(s) {
    return (s || '').replace(/[&<>"]/g, (c) => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;' }[c]));
  }

  function badge(ev) {
    // The duplicate badge leads. A hidden row is out of the public calendar whatever its
    // live-music verdict says, so showing the verdict first would describe a row by a flag
    // that currently has no effect.
    //
    // Named, not numbered: "duplicate of Sub Rosa" is something an admin can recognise;
    // "duplicate of 41" is not. The name can be missing if the survivor was deleted
    // between the two queries, so fall back rather than printing "undefined".
    let dupe = '';
    if (ev.duplicate_of_id) {
      const of = ev.duplicate_of_name
        ? 'duplicate of "' + esc(ev.duplicate_of_name) + '"'
        : 'hidden as a duplicate';
      dupe = '<span class="b dupe">' + of + '</span> ';
    } else if (ev.hidden_duplicate_count) {
      const n = ev.hidden_duplicate_count;
      dupe = '<span class="b dupe">' + n + ' hidden duplicate' + (n === 1 ? '' : 's') +
             '</span> ';
    }
    if (ev.is_manual_override)
      return dupe + '<span class="b manual">manual: ' + (ev.is_live_music ? 'live' : 'non-live') + '</span>';
    return dupe + '<span class="b ' + (ev.is_live_music ? 'live' : 'nonlive') + '">' +
           (ev.is_live_music ? 'live' : 'non-live') + '</span> ' +
           '<span class="reason">' + esc(ev.classification_reason || '') + '</span>';
  }

  function approveAction(ev, isSeries, n) {
    const suffix = (isSeries && n > 1) ? ' (' + n + ')' : '';
    if (ev.is_approved && !isSeries) {
      return '<button class="ok" onclick="unapprove(' + ev.id + ',false)">approved ✓</button>';
    }
    const fn = isSeries ? 'approve(' + ev.id + ',true)' : 'approve(' + ev.id + ',false)';
    return '<button onclick="' + fn + '">approve' + suffix + '</button>';
  }

  function actions(ev) {
    // A hidden row gets one action and no others. Its classification is moot while it is
    // hidden, and offering "mark live" on a row nobody can see invites the admin to spend
    // a decision on something with no effect.
    //
    // "not a duplicate" says what clicking it asserts. "unfold" only meant anything to a
    // reader who already knew the folding metaphor — and that metaphor was wrong anyway:
    // it implies the two rows were combined, when nothing is combined and the row is only
    // hidden with a pointer to the survivor.
    if (ev.duplicate_of_id) {
      return '<button onclick="unfold(' + ev.id + ')">not a duplicate</button>';
    }
    // Delete is offered only on hand-added rows, matching the endpoint. A scraped event
    // would return on the next scrape, so the button would look broken; and it is the one
    // control here that destroys rather than hides, so it should not appear on rows where
    // hiding is the right answer.
    let a = ev.is_manually_created
      ? '<button class="danger" onclick="deleteEvent(' + ev.id + ',' + JSON.stringify(esc(ev.name)) + ')">delete</button> '
      : '';
    a += approveAction(ev, false, 1) + ' ';
    if (ev.is_manual_override) {
      a += '<button onclick="clearOv(' + ev.id + ')">clear override</button>';
    } else {
      a += '<button onclick="ov(' + ev.id + ',true)">mark live</button>';
      a += '<button onclick="ov(' + ev.id + ',false)">mark non-live</button>';
    }
    if (ev.series_override_id) {
      a += ' <span class="series">series: ' + (ev.series_override_is_live ? 'live' : 'non-live') +
           ' <button onclick="delSeries(' + ev.series_override_id + ')">remove</button></span>';
    } else {
      a += ' <button onclick="series(' + ev.id + ',true)">series live</button>';
      a += '<button onclick="series(' + ev.id + ',false)">series non-live</button>';
    }
    return a;
  }

  // Grouping. Events sharing a venue and series_key collapse into one expandable
  // row. series_key comes from the server's normalize_series_name, the same key a
  // series override matches on — so what you see grouped is exactly what a series
  // action will affect. GROUPS is rebuilt on every load; `expanded` is keyed by
  // series so open rows survive the re-render that follows an action.
  let GROUPS = [];
  const expanded = new Set();

  function groupKeyOf(ev) {
    // A blank series_key would otherwise collapse unrelated events into one row.
    if (!ev.series_key) return 'ev||' + ev.id;
    return 'series||' + (ev.venue_slug || '') + '||' + ev.series_key;
  }

  function buildGroups(evs) {
    const map = new Map();
    evs.forEach((ev) => {
      const k = groupKeyOf(ev);
      if (!map.has(k)) map.set(k, []);
      map.get(k).push(ev);
    });
    return Array.from(map.entries());
  }

  function groupBadge(evs) {
    const live = evs.filter((e) => e.is_live_music).length;
    if (live === evs.length) return '<span class="b live">live</span>';
    if (live === 0) return '<span class="b nonlive">non-live</span>';
    return '<span class="b mixed">mixed</span> <span class="reason">' +
           live + ' live / ' + (evs.length - live) + ' non-live</span>';
  }

  function seriesActions(ev) {
    if (ev.series_override_id) {
      return '<span class="series">series: ' + (ev.series_override_is_live ? 'live' : 'non-live') +
             ' <button onclick="delSeries(' + ev.series_override_id + ')">remove</button></span>';
    }
    // Put the blast radius on the button. series_size counts every matching event in
    // the reclassify range, not just the rows on screen, so a collapsed or filtered
    // view can't make the action look smaller than it is. Omitted at 1, where there
    // is no series to speak of.
    const n = ev.series_size > 1 ? ' (' + ev.series_size + ')' : '';
    const t = ev.series_size > 1
      ? ' title="applies to ' + ev.series_size + ' events at this venue, including ones not shown"'
      : '';
    return '<button' + t + ' onclick="series(' + ev.id + ',true)">series live' + n + '</button>' +
           '<button' + t + ' onclick="series(' + ev.id + ',false)">series non-live' + n + '</button>';
  }

  // Event ids whose detail panel is open. Like `expanded`, this is keyed by id so
  // open panels survive the re-render that follows every action.
  const detailOpen = new Set();

  function toggleDetail(id) {
    if (detailOpen.has(id)) detailOpen.delete(id); else detailOpen.add(id);
    renderGroups();
  }

  function detailRow(ev) {
    let bits = '';
    if (ev.genre) bits += '<div><span class="dk">genre</span> ' + esc(ev.genre) + '</div>';
    if (ev.age_restriction) bits += '<div><span class="dk">ages</span> ' + esc(ev.age_restriction) + '</div>';
    if (ev.artist && ev.artist !== ev.name) bits += '<div><span class="dk">listed as</span> ' + esc(ev.name) + '</div>';
    if (ev.description) bits += '<div class="desc">' + esc(ev.description) + '</div>';
    if (ev.ticket_url) {
      bits += '<div><a href="' + esc(ev.ticket_url) + '" target="_blank" rel="noopener noreferrer">open venue page</a></div>';
    }
    // Most events carry no description at all, so say so rather than opening an
    // empty panel that looks broken.
    if (!bits) bits = '<div class="dk">no description, genre, or link on this event</div>';
    return '<tr class="detail"><td></td><td></td><td colspan="3">' + bits + '</td></tr>';
  }

  function eventRow(ev, cls) {
    const open = detailOpen.has(ev.id);
    return '<tr class="' + cls + ' erow' + (open ? ' eopen' : '') + '" onclick="toggleDetail(' + ev.id + ')">' +
      selCell('e' + ev.id, isSelectable(ev) ? [ev.id] : [],
              'select ' + (ev.artist || ev.name) + ', ' + ev.date) +
      '<td>' + ev.date + '</td>' +
      '<td>' + esc(ev.artist || ev.name) + '<div class="sub">' + esc(ev.venue_name || '') + '</div></td>' +
      '<td>' + badge(ev) + '</td>' +
      '<td class="actions" onclick="event.stopPropagation()">' + actions(ev) + '</td></tr>' +
      (open ? detailRow(ev) : '');
  }

  function groupRow(i, evs) {
    const first = evs[0], last = evs[evs.length - 1];
    const open = expanded.has(GROUPS[i][0]);
    const dates = first.date === last.date ? first.date : first.date + ' - ' + last.date;
    const ids = selectableIdsOf(evs);
    return '<tr class="grow" onclick="toggleGroup(' + i + ')">' +
      selCell('g' + i, ids, 'select all ' + ids.length + ' listed dates of ' + first.name) +
      '<td><span class="caret">' + (open ? 'v' : '>') + '</span>' + dates + '</td>' +
      '<td>' + esc(first.name) + ' <span class="gcount">(' + evs.length + ' dates)</span>' +
        '<div class="sub">' + esc(first.venue_name || '') + '</div></td>' +
      '<td>' + groupBadge(evs) + '</td>' +
      '<td class="actions" onclick="event.stopPropagation()">' +
        approveAction(first, true, first.series_size) + ' ' + seriesActions(first) +
      '</td></tr>';
  }

  function renderGroups() {
    if (!GROUPS.length) {
      $('#tbody').innerHTML = '<tr><td colspan="5" class="empty">no events</td></tr>';
      syncSelection();
      return;
    }
    let html = '';
    GROUPS.forEach((entry, i) => {
      const evs = entry[1];
      // A one-off event has nothing to collapse, so render it as a plain row.
      if (evs.length === 1) { html += eventRow(evs[0], ''); return; }
      html += groupRow(i, evs);
      if (expanded.has(entry[0])) {
        evs.forEach((ev) => { html += eventRow(ev, 'child'); });
      }
    });
    $('#tbody').innerHTML = html;
    syncSelection();
  }

  function toggleGroup(i) {
    const k = GROUPS[i][0];
    if (expanded.has(k)) expanded.delete(k); else expanded.add(k);
    renderGroups();
  }

  // --- Multi-select (#135) ---
  //
  // `selected` holds event ids. It is pruned to SELECTABLE — the markable rows of the
  // response on screen — every time the list renders, so it can never carry an event a
  // filter has hidden. Checkboxes are updated in place by syncSelection() rather than by
  // re-rendering the table, which would throw away keyboard focus on every tick.
  const BULK_MAX = 1000;  // MAX_BULK_IDS in app/api/admin.py
  const selected = new Set();
  let SELECTABLE = new Set();
  let selAnchor = null;  // data-key of the last box clicked, for shift-click ranges

  // A row hidden as a duplicate offers no mark buttons (see actions()), so it offers no
  // checkbox either: a bulk mark must not do what the single row refuses to offer.
  function isSelectable(ev) { return !ev.duplicate_of_id; }

  function selectableIdsOf(evs) { return evs.filter(isSelectable).map((ev) => ev.id); }

  function pruneSelection(sel, allowed) {
    Array.from(sel).forEach((id) => { if (!allowed.has(id)) sel.delete(id); });
    return sel;
  }

  // Keys from `a` to `b` inclusive, in list order. Falls back to just `b` when the anchor
  // is no longer on screen, so a stale anchor can never widen a range unexpectedly.
  function rangeBetween(keys, a, b) {
    const i = keys.indexOf(a), j = keys.indexOf(b);
    if (i < 0 || j < 0) return [b];
    return keys.slice(Math.min(i, j), Math.max(i, j) + 1);
  }

  function selCell(key, ids, label) {
    if (!ids.length) return '<td class="sel"></td>';
    const all = ids.every((id) => selected.has(id));
    return '<td class="sel" onclick="event.stopPropagation()"><label class="selhit">' +
      '<input type="checkbox" class="rowsel" data-key="' + key + '" data-ids="' + ids.join(',') + '"' +
      (all ? ' checked' : '') + ' aria-label="' + esc(label) + '" onclick="selClick(event)">' +
      '</label></td>';
  }

  function idsOf(box) { return box.dataset.ids.split(',').map(Number); }

  function selClick(e) {
    const box = e.target, on = box.checked;
    let boxes = [box];
    if (e.shiftKey && selAnchor) {
      const all = Array.from(document.querySelectorAll('#tbody input.rowsel'));
      const span = rangeBetween(all.map((b) => b.dataset.key), selAnchor, box.dataset.key);
      boxes = all.filter((b) => span.indexOf(b.dataset.key) >= 0);
    }
    boxes.forEach((b) => idsOf(b).forEach((id) => {
      if (on) selected.add(id); else selected.delete(id);
    }));
    selAnchor = box.dataset.key;
    syncSelection();
  }

  function toggleSelectAll() {
    if (SELECTABLE.size && selected.size === SELECTABLE.size) selected.clear();
    else SELECTABLE.forEach((id) => selected.add(id));
    syncSelection();
  }

  function clearSelection() {
    selected.clear();
    selAnchor = null;
    syncSelection();
  }

  function syncSelection() {
    document.querySelectorAll('#tbody input.rowsel').forEach((b) => {
      const ids = idsOf(b), n = ids.filter((id) => selected.has(id)).length;
      b.checked = n === ids.length;
      b.indeterminate = n > 0 && n < ids.length;
      b.closest('tr').classList.toggle('selrow', n > 0);
    });
    const n = selected.size, total = SELECTABLE.size;
    const all = $('#selAll');
    all.checked = total > 0 && n === total;
    all.indeterminate = n > 0 && n < total;
    all.disabled = total === 0;
    $('#bulkBar').classList.toggle('hidden', n === 0 || state.view !== 'queue');
    $('#bulkCount').textContent = n + ' selected';
    $('#bulkAll').textContent = 'select all ' + total + ' listed';
    $('#bulkAll').classList.toggle('hidden', n === total);
    $('#selLive').textContent = n ? n + ' selected' : '';
  }

  function setBulkBusy(busy) {
    ['#bulkLive', '#bulkNonLive', '#bulkAll', '#bulkClear'].forEach((id) => { $(id).disabled = busy; });
  }

  function bulkSummary(r, isLive) {
    const n = r.updated.length, m = r.missing.length;
    let msg = 'Marked ' + n + ' event' + (n === 1 ? '' : 's') + ' ' + (isLive ? 'live' : 'non-live') + '.';
    if (m) msg += ' ' + m + ' no longer existed (deleted or removed by a scrape since the page loaded) and ' +
                  (m === 1 ? 'was' : 'were') + ' skipped.';
    return msg;
  }

  async function bulkMark(isLive) {
    // Intersected again here rather than trusted: the selection is pruned on render, and
    // this keeps that guarantee even if a future code path forgets to.
    const ids = Array.from(selected).filter((id) => SELECTABLE.has(id));
    if (!ids.length) return;
    $('#err').textContent = '';
    $('#ok').textContent = '';
    if (ids.length > BULK_MAX) {
      showError({ message: 'At most ' + BULK_MAX + ' events can be marked at once; ' + ids.length + ' are selected.' });
      return;
    }
    const label = isLive ? 'live' : 'non-live';
    if (!confirm('Mark ' + ids.length + ' event' + (ids.length === 1 ? '' : 's') + ' ' + label + '?\\n\\n' +
                 'Same as pressing "mark ' + label + '" on each one: each gets a manual override ' +
                 'that series rules and later scrapes will not change, and is approved. ' +
                 'No series rule is created.')) return;
    setBulkBusy(true);
    try {
      const r = await api('/admin/api/events/bulk-override',
        { method: 'POST', body: JSON.stringify({ event_ids: ids, is_live_music: isLive }) });
      selected.clear();
      $('#ok').textContent = bulkSummary(r, isLive);
    } catch (e) {
      // Nothing was written (the server commits all found rows or none), so the selection
      // is kept for a retry.
      showError(e);
      return;
    } finally {
      setBulkBusy(false);
    }
    reload();
  }

  function render(evs, count, total, approvedHidden) {
    GROUPS = buildGroups(evs);
    // The selection may only ever hold rows this response lists. Anything a new filter,
    // search or toggle has dropped leaves the selection here, before it can be acted on.
    SELECTABLE = new Set(selectableIdsOf(evs));
    pruneSelection(selected, SELECTABLE);
    // Group anchors are positional ('g3'), so one from the previous list could name a
    // different series now.
    selAnchor = null;
    const seriesCount = GROUPS.filter((g) => g[1].length > 1).length;
    const hidden = approvedHidden ? ' · ' + approvedHidden + ' approved hidden' : '';
    // Say when the view is partial. A series action reaches every matching event,
    // including ones cut off by the row cap or hidden by future-only, so a silent
    // count would understate what a series button affects.
    const truncated = total > count;
    $('#count').innerHTML =
      (truncated ? '<span class="warn">' + count + ' of ' + total + ' shown</span>'
                 : count + ' event(s)') +
      (seriesCount ? ', ' + seriesCount + ' series' : '') +
      (state.futureOnly ? ' · past dates hidden' : '') + hidden;
    renderGroups();
  }

  async function load() {
    const q = new URLSearchParams({
      filter: state.filter,
      search: state.search,
      future_only: state.futureOnly ? 'true' : 'false',
      show_approved: state.showApproved ? 'true' : 'false',
    });
    const data = await api('/admin/api/events?' + q.toString());
    render(data.events, data.count, data.total, data.approved_hidden);
  }

  // --- Duplicate review (#63) ---

  function timeLabel(ev) {
    // Time is the field that actually distinguishes an early show from a late one, so it
    // is the most useful thing to put next to two near-identical titles.
    const t = ev.show_time || ev.doors_time;
    if (!t) return '<span class="cm">no time listed</span>';
    const kind = ev.show_time ? 'show' : 'doors';
    return '<span class="cm">' + kind + ' ' + esc(t.slice(0, 5)) + '</span>';
  }

  function clusterRow(ev, survivors) {
    if (ev.duplicate_of_id) {
      const of = ev.duplicate_of_name
        ? 'duplicate of "' + esc(ev.duplicate_of_name) + '"'
        : 'hidden as a duplicate';
      return '<div class="crow hiddenrow">' +
        '<span class="ct">' + esc(ev.name) + '</span>' + timeLabel(ev) +
        '<span class="b dupe">' + of + '</span>' +
        '<button onclick="unfold(' + ev.id + ')">not a duplicate</button></div>';
    }
    // "keep this one" acts on the row the admin wants to survive, and hides every other
    // visible row in the cluster as a duplicate of it. Acting on the winner rather than
    // the loser is
    // deliberate: a "mark as duplicate" button sits on the row that loses and forces the
    // admin to reason about the other row while clicking this one, which is how the wrong
    // row gets hidden.
    const others = survivors.filter((s) => s !== ev.id);
    const n = others.length;
    const label = n === 1 ? 'keep this one' : 'keep this one (hides ' + n + ')';
    return '<div class="crow">' +
      '<span class="ct">' + esc(ev.name) + '</span>' + timeLabel(ev) +
      (ev.is_manually_created ? '<span class="b manual">hand-added</span>' : '') +
      (ev.is_approved ? '<span class="b live">approved</span>' : '') +
      '<button class="keep" onclick="absorb(' + ev.id + ',[' + others.join(',') + '])">' +
        label + '</button></div>';
  }

  function renderDuplicates(data) {
    const shown = data.count, total = data.total;
    $('#dupeCount').innerHTML = total
      ? (shown < total ? '<span class="warn">' + shown + ' of ' + total + ' shown</span>'
                       : shown + ' cluster(s)')
      : '';
    if (!data.clusters.length) {
      $('#dupes').innerHTML = '<div class="empty">no venue has two listings on one night' +
        (state.dupeFutureOnly ? ' from today onward' : '') + '</div>';
      return;
    }
    let html = '';
    data.clusters.forEach((c) => {
      const survivors = c.events.filter((e) => !e.duplicate_of_id).map((e) => e.id);
      html += '<div class="cluster">' +
        '<div class="chead"><span class="cv">' + esc(c.venue_name || 'unknown venue') + '</span>' +
        '<span class="cd">' + c.date + '</span><span class="sp"></span>' +
        // Surfaced so the ordering is legible: a queue whose top score is low means
        // nothing likely is left, rather than looking like the sort is broken.
        '<span class="score">similarity ' + c.score.toFixed(2) + '</span></div>';
      c.events.forEach((ev) => { html += clusterRow(ev, survivors); });
      html += '</div>';
    });
    $('#dupes').innerHTML = html;
  }

  async function loadDuplicates() {
    const q = new URLSearchParams({ future_only: state.dupeFutureOnly ? 'true' : 'false' });
    renderDuplicates(await api('/admin/api/duplicates?' + q.toString()));
  }

  function showError(e) {
    $('#err').textContent = (e && (e.detail || e.message)) || 'something went wrong';
  }

  // Every fold action goes through here. The catch has to live in the *action*, not in
  // reload(): api() throws, so an uncaught rejection escapes the click handler entirely
  // and reload() is never reached — the admin sees an unchanged page and no message,
  // which is the silent failure the error line exists to prevent. The fold endpoints
  // refuse a chain with a sentence naming the row to use instead, and that sentence is
  // the whole value of surfacing it.
  async function foldAction(fn) {
    $('#err').textContent = '';
    try {
      await fn();
    } catch (e) {
      showError(e);
      return;
    }
    reload();
  }

  async function deleteEvent(id, name) {
    // Named in the prompt, because "delete this event?" on a list of near-identical rows
    // is how the wrong one goes. Says permanent, because unlike hiding it is.
    if (!confirm('Delete "' + name + '" permanently?\\n\\n' +
                 'This cannot be undone. Only hand-added events can be deleted.')) return;
    await foldAction(async () => {
      const r = await api('/admin/api/events/' + id, { method: 'DELETE' });
      // Deleting a survivor un-hides whatever was folded into it (ON DELETE SET NULL), so
      // the calendar can gain rows from a delete. Surprising enough to say out loud.
      if (r && r.restored_duplicates) {
        $('#ok').textContent = 'Deleted. ' + r.restored_duplicates + ' listing' +
          (r.restored_duplicates === 1 ? '' : 's') +
          ' that had been hidden as duplicates of it are visible again.';
      }
    });
  }

  async function deleteVenue(id, name) {
    if (!confirm('Delete the venue "' + name + '" permanently?\\n\\n' +
                 'Only possible while it has no events at all.')) return;
    await foldAction(() => api('/admin/api/venues/' + id, { method: 'DELETE' }));
    if (state.view === 'add') { await loadVenues(null); await loadManualLists(); }
  }

  async function absorb(survivorId, duplicateIds) {
    // Folding hides rows rather than deleting them, and every fold is undoable from the
    // row it creates — so this asks once, plainly, rather than with a scary warning.
    const n = duplicateIds.length;
    if (!confirm('Hide ' + n + ' other listing' + (n === 1 ? '' : 's') +
                 ' on this night, keeping the one you chose?\\n\\n' +
                 'They stay in the database, and you can restore any of them here at any time.')) return;
    await foldAction(() => api('/admin/api/events/' + survivorId + '/absorb',
              { method: 'POST', body: JSON.stringify({ duplicate_ids: duplicateIds }) }));
  }

  async function unfold(id) {
    await foldAction(() => api('/admin/api/events/' + id + '/unfold', { method: 'POST' }));
  }

  // --- Manual event entry ---

  const NEW_VENUE = '__new__';

  function venueChanged() {
    const isNew = $('#fVenue').value === NEW_VENUE;
    $('#newVenue').classList.toggle('hidden', !isNew);
    // required is toggled rather than fixed in the markup: a hidden required field blocks
    // submit with a browser message pointing at something the admin cannot see.
    ['#nvName', '#nvCity'].forEach((id) => { $(id).required = isNew; });

    const opt = $('#fVenue').selectedOptions[0];
    const n = opt && opt.dataset.count ? Number(opt.dataset.count) : null;
    $('#fVenueNote').textContent = isNew || n === null ? ''
      : (n === 0 ? 'nothing else coming up at this venue'
                 : n + ' other event' + (n === 1 ? '' : 's') + ' coming up here');
  }

  async function loadVenues(selectId) {
    const data = await api('/admin/api/venues');
    VENUES = data;
    const opt = (v) =>
      '<option value="' + v.id + '" data-count="' + v.upcoming_event_count + '">' +
      esc(v.name) + ' · ' + esc(v.city) + '</option>';
    // Scraped and hand-added are separated because they answer different questions —
    // "a real room hosting something its listings won't carry" versus "there is no venue".
    // One alphabetical list buries the second kind as soon as there are a few.
    let html = '<option value="" disabled' + (selectId ? '' : ' selected') + '>choose…</option>';
    if (data.manual.length) {
      html += '<optgroup label="promoters and one-offs">' + data.manual.map(opt).join('') + '</optgroup>';
    }
    html += '<optgroup label="scraped venues">' + data.scraped.map(opt).join('') + '</optgroup>';
    html += '<option value="' + NEW_VENUE + '">＋ new promoter or venue…</option>';
    $('#fVenue').innerHTML = html;
    if (selectId) $('#fVenue').value = String(selectId);

    // Offer the cities already in use, so a new promoter lands in an existing group
    // instead of creating "durham" alongside "Durham" and splitting the sidebar.
    const cities = [...new Set(data.scraped.concat(data.manual).map((v) => v.city))].sort();
    $('#cityList').innerHTML = cities.map((c) => '<option value="' + esc(c) + '"></option>').join('');

    // The promoters an admin has created, with a way to remove one entered by mistake.
    // Scraped venues are deliberately absent: they cannot be deleted, so listing them here
    // would only offer a button that always refuses.
    if (!data.manual.length) {
      $('#venueList').innerHTML = '';
    } else {
      $('#venueList').innerHTML = '<h2>Venues you have added</h2>' +
        '<p class="hint">Delete removes the venue itself. It only works once the venue has ' +
        'no events at all — otherwise removing it would take them with it.</p>' +
        data.manual.map((v) => {
          const n = v.upcoming_event_count;
          const busy = n > 0;
          if (editing && editing.kind === 'venue' && editing.id === v.id) return venueEditor(v);
          return '<div class="vrow">' +
            '<span class="sw" style="background:' + esc(v.color) + '"></span>' +
            '<span class="vn">' + esc(v.name) + '</span>' +
            '<span class="cm">' + esc(v.city) + '</span>' +
            '<span class="cm">' + (busy ? n + ' upcoming' : 'nothing upcoming') + '</span>' +
            '<button onclick="startEditVenue(' + v.id + ')">edit</button>' +
            '<button class="danger"' + (busy ? ' disabled title="delete its events first"' : '') +
              ' onclick="deleteVenue(' + v.id + ',' + JSON.stringify(esc(v.name)) + ')">delete</button>' +
            '</div>';
        }).join('');
    }
    venueChanged();
  }

  // --- Editing what has been added ---
  //
  // Both editors are inline and one-at-a-time: the row turns into a form in place, so
  // there is no dialog to lose track of and no second copy of the list to keep in sync.
  // Only hand-added rows appear here at all, because the endpoints refuse anything else
  // -- a seeded venue is overwritten by seed_venues() on the next boot, and a scraped
  // event by the next scrape, so offering the button would be offering a silent revert.

  let editing = null;   // {kind: 'venue' | 'event' | 'submission', id} or null

  function editorField(id, label, value, type, extra) {
    return '<div class="f"><label for="' + id + '">' + label + '</label>' +
      '<input id="' + id + '" type="' + (type || 'text') + '" value="' +
      esc(value == null ? '' : String(value)) + '"' + (extra || '') + '></div>';
  }

  function cancelEdit() {
    const kind = editing && editing.kind;
    editing = null;
    if (kind === 'venue') loadVenues(null); else loadManualLists();
  }

  function startEditVenue(id) {
    editing = { kind: 'venue', id: id };
    loadVenues(null);
  }

  function startEditEvent(id) {
    editing = { kind: 'event', id: id };
    loadManualLists();
  }

  function venueEditor(v) {
    return '<div class="vedit">' +
      '<div class="grid">' +
        editorField('eName', 'name', v.name) +
        editorField('eCity', 'city', v.city, 'text', ' list="cityList"') +
        editorField('eWebsite', 'website', v.website, 'url') +
        editorField('eColor', 'colour', v.color, 'color') +
      '</div>' +
      '<p class="hint">The web address people use for this venue does not change when the ' +
      'name does, and neither does anything already saved in someone\u2019s saved favourites — ' +
      'they keep the old name until they re-add the show.</p>' +
      '<div class="actions">' +
        '<button class="go" onclick="saveVenue(' + v.id + ')">save</button>' +
        '<button onclick="cancelEdit()">cancel</button>' +
      '</div></div>';
  }

  async function saveVenue(id) {
    const body = {
      name: ($('#eName').value || '').trim(),
      city: ($('#eCity').value || '').trim(),
      website: ($('#eWebsite').value || '').trim() || null,
      color: $('#eColor').value,
    };
    await foldAction(() => api('/admin/api/venues/' + id, {
      method: 'PATCH', body: JSON.stringify(body),
    }));
    editing = null;
    await loadVenues(null);
  }

  function eventEditor(ev) {
    return '<div class="vedit">' +
      '<div class="grid">' +
        editorField('gName', 'name', ev.name) +
        editorField('gDate', 'date', ev.date, 'date') +
        editorField('gTime', 'show time', ev.show_time || '', 'time') +
        editorField('gArtist', 'artist', ev.artist) +
        '<div class="f wide"><label for="gUrl">ticket link</label>' +
          '<input id="gUrl" type="url" value="' + esc(ev.ticket_url || '') + '"></div>' +
      '</div>' +
      '<div class="actions">' +
        '<button class="go" onclick="saveEvent(' + ev.id + ')">save</button>' +
        '<button onclick="cancelEdit()">cancel</button>' +
      '</div></div>';
  }

  async function saveEvent(id) {
    // Sent whether or not they changed, which is safe: the endpoint treats a field it
    // was given as a field to set, and these are all fields this form owns. What it
    // must not do is send fields the form does not show, which would clear them.
    const body = {
      name: ($('#gName').value || '').trim(),
      date: $('#gDate').value,
      show_time: $('#gTime').value || null,
      artist: ($('#gArtist').value || '').trim() || null,
      ticket_url: ($('#gUrl').value || '').trim() || null,
    };
    await foldAction(() => api('/admin/api/events/' + id, {
      method: 'PATCH', body: JSON.stringify(body),
    }));
    editing = null;
    await loadManualLists();
  }

  async function loadManualLists() {
    // Every hand-added event, past ones included: a typo in last month's show is still
    // worth fixing, and they are few enough that hiding them would only mean an admin
    // could not find one. Pending submissions lead the same list — they become exactly
    // these rows once approved, so a second list elsewhere would split one queue in two.
    const [data, subs] = await Promise.all([
      api('/admin/api/events?filter=all&show_approved=true&manual_only=true'),
      api('/admin/api/submissions'),
    ]);
    SUBMISSIONS = subs.submissions || [];
    setPendingCount(subs.count);
    const rows = data.events || [];
    if (!rows.length && !SUBMISSIONS.length) {
      $('#manualEventList').innerHTML = '';
      return;
    }
    $('#manualEventList').innerHTML = '<h2>Events added by hand</h2>' +
      '<p class="hint">Only these can be edited here. A scraped listing is rewritten by ' +
      'the next scrape, so a correction to one would not survive the night.' +
      (SUBMISSIONS.length ? ' <b>pending</b> rows were proposed through the show form and ' +
        'are not on the calendar until you approve them.' : '') + '</p>' +
      SUBMISSIONS.map((s) =>
        (editing && editing.kind === 'submission' && editing.id === s.id)
          ? submissionEditor(s) : submissionRow(s)).join('') +
      rows.map((ev) => {
        if (editing && editing.kind === 'event' && editing.id === ev.id) return eventEditor(ev);
        return '<div class="vrow">' +
          '<span class="vn">' + esc(ev.name) + '</span>' +
          '<span class="cm">' + esc(ev.date) + '</span>' +
          '<span class="cm">' + esc(ev.venue_name || '') + '</span>' +
          (ev.submitted_by ? '<span class="cm">via ' + esc(ev.submitted_by) + '</span>' : '') +
          '<button onclick="startEditEvent(' + ev.id + ')">edit</button>' +
          '<button class="danger" onclick="deleteEvent(' + ev.id + ',' +
            JSON.stringify(esc(ev.name)) + ')">delete</button>' +
        '</div>';
      }).join('');
  }

  // --- Proposed shows (/new-shows-form) ---
  //
  // A submission is not an event until it is approved, so these rows carry their own
  // actions: review (an inline editor, like the others above), approve and reject. The
  // approve endpoint builds the venue and event through the same code as the form above,
  // so nothing here re-checks what the server already will.

  let VENUES = null;      // the last /admin/api/venues response, for the editor's picker
  let SUBMISSIONS = [];   // pending submissions, as last loaded

  function setPendingCount(n) {
    $('#pendingTab').textContent = n ? ' · ' + n + ' pending' : '';
    $('#pendingJump').classList.toggle('hidden', !n);
    $('#pendingJump').innerHTML = !n ? '' :
      n + ' proposed show' + (n === 1 ? ' is' : 's are') + ' waiting for review. ' +
      '<a href="#manualEventList">jump to ' + (n === 1 ? 'it' : 'them') + ' ↓</a>';
  }

  // The tab label is visible from every view, so the count is fetched on load rather
  // than only when the add tab is opened — otherwise nothing would say a show was waiting.
  async function refreshPendingCount() {
    try { setPendingCount((await api('/admin/api/submissions')).count); } catch (_) {}
  }

  function submissionVenueLabel(s) {
    if (s.venue_id) return esc(s.venue_name || ('venue ' + s.venue_id));
    if (s.new_venue_name) {
      return 'new venue: ' + esc(s.new_venue_name) + (s.new_venue_city ? ' · ' + esc(s.new_venue_city) : '');
    }
    return '<span class="warn">no venue — review to choose one</span>';
  }

  function submissionRow(s) {
    return '<div class="vrow pend">' +
      '<span class="b pending">pending</span>' +
      '<span class="vn">' + esc(s.name) + '</span>' +
      '<span class="cm">' + esc(s.date) + '</span>' +
      '<span class="cm">' + submissionVenueLabel(s) + '</span>' +
      '<span class="cm">from ' + esc(s.submitted_by) + '</span>' +
      '<button onclick="startEditSubmission(' + s.id + ')">review</button>' +
      '<button class="ok" onclick="approveSubmission(' + s.id + ')">approve</button>' +
      '<button class="danger" onclick="rejectSubmission(' + s.id + ')">reject</button>' +
    '</div>';
  }

  function startEditSubmission(id) {
    editing = { kind: 'submission', id: id };
    loadManualLists();
  }

  // A field that can be hidden as part of the new-venue group.
  function subField(id, label, value, type, cls) {
    return '<div class="f' + (cls ? ' ' + cls : '') + '"><label for="' + id + '">' + label + '</label>' +
      '<input id="' + id + '" type="' + (type || 'text') + '" value="' +
      esc(value == null ? '' : String(value)) + '"></div>';
  }

  function submissionVenueOptions(s) {
    const opt = (v) => '<option value="' + v.id + '"' + (v.id === s.venue_id ? ' selected' : '') +
      '>' + esc(v.name) + ' · ' + esc(v.city) + '</option>';
    // The proposed venue first and selected when that is what they sent, so the
    // default action is "approve what was proposed" and remapping is a deliberate change.
    let html = '<option value="' + NEW_VENUE + '"' + (s.venue_id ? '' : ' selected') + '>' +
      (s.new_venue_name ? 'new venue, as proposed: ' + esc(s.new_venue_name) : '＋ new venue…') + '</option>';
    if (VENUES && VENUES.manual.length) {
      html += '<optgroup label="promoters and one-offs">' + VENUES.manual.map(opt).join('') + '</optgroup>';
    }
    if (VENUES) html += '<optgroup label="scraped venues">' + VENUES.scraped.map(opt).join('') + '</optgroup>';
    return html;
  }

  function submissionEditor(s) {
    const isNew = !s.venue_id;
    const nv = 'snv' + (isNew ? '' : ' hidden');
    return '<div class="vedit">' +
      '<p class="hint">Proposed by <span class="who">' + esc(s.submitted_by) + '</span>' +
        (s.submitted_at ? ' on ' + esc(s.submitted_at.slice(0, 10)) : '') + '.' +
        (s.note ? ' Their note: <span class="who">' + esc(s.note) + '</span>' : '') + '</p>' +
      '<div class="grid">' +
        '<div class="f wide"><label for="sVenue">venue</label>' +
          '<select id="sVenue" onchange="submissionVenueChanged()">' + submissionVenueOptions(s) + '</select>' +
          '<span class="note">if the proposed venue is already listed under another name, ' +
          'choose that one so approving doesn’t create a second copy</span></div>' +
        subField('sNvName', 'new venue name', s.new_venue_name, 'text', nv) +
        subField('sNvCity', 'new venue city', s.new_venue_city, 'text', nv) +
        subField('sNvWebsite', 'new venue website', s.new_venue_website, 'url', nv) +
        subField('sName', 'name', s.name) +
        subField('sArtist', 'artist', s.artist) +
        subField('sSupport', 'support', s.support_artists) +
        subField('sDate', 'date', s.date, 'date') +
        subField('sShow', 'show time', s.show_time, 'time') +
        subField('sDoors', 'doors', s.doors_time, 'time') +
        subField('sAge', 'ages', s.age_restriction) +
        subField('sPriceMin', 'price from', s.price_min, 'number') +
        subField('sPriceMax', 'price to', s.price_max, 'number') +
        subField('sGenre', 'genre', s.genre) +
        subField('sUrl', 'ticket link', s.ticket_url, 'url', 'wide') +
        '<div class="f wide"><label for="sDesc">description</label>' +
          '<textarea id="sDesc">' + esc(s.description || '') + '</textarea></div>' +
        '<div class="f check wide"><input id="sLive" type="checkbox"' + (s.is_live_music ? ' checked' : '') + '>' +
          '<label for="sLive">live music</label></div>' +
      '</div>' +
      '<div class="actions">' +
        '<button class="go" onclick="saveSubmission(' + s.id + ', true)">save + approve</button>' +
        '<button onclick="saveSubmission(' + s.id + ', false)">save</button>' +
        '<button onclick="cancelEdit()">cancel</button>' +
      '</div></div>';
  }

  function submissionVenueChanged() {
    const isNew = $('#sVenue').value === NEW_VENUE;
    document.querySelectorAll('.vedit .snv').forEach((el) => el.classList.toggle('hidden', !isNew));
  }

  function submissionBodyFromEditor(s) {
    const isNew = $('#sVenue').value === NEW_VENUE;
    const num = (id) => { const v = fieldValue(id); return v === null ? null : Number(v); };
    return {
      venue_id: isNew ? null : Number($('#sVenue').value),
      new_venue_name: isNew ? fieldValue('#sNvName') : null,
      new_venue_city: isNew ? fieldValue('#sNvCity') : null,
      new_venue_website: isNew ? fieldValue('#sNvWebsite') : null,
      name: fieldValue('#sName'),
      date: fieldValue('#sDate'),
      artist: fieldValue('#sArtist'),
      support_artists: fieldValue('#sSupport'),
      show_time: fieldValue('#sShow'),
      doors_time: fieldValue('#sDoors'),
      age_restriction: fieldValue('#sAge'),
      price_min: num('#sPriceMin'),
      price_max: num('#sPriceMax'),
      genre: fieldValue('#sGenre'),
      ticket_url: fieldValue('#sUrl'),
      description: fieldValue('#sDesc'),
      is_live_music: $('#sLive').checked,
      // Not editable here — it is the submitter's message to the reviewer — but the edit
      // replaces every field, so it has to be sent back as it was.
      note: s.note,
    };
  }

  // After anything that can create a venue or retire a submission: both lists, and the
  // form's venue picker, which an approval may have just added to.
  async function afterSubmissionChange() {
    try {
      await loadVenues($('#fVenue').value || null);
      await loadManualLists();
    } catch (e) {
      showError(e);
    }
  }

  async function approveRequest(id) {
    const r = await api('/admin/api/submissions/' + id + '/approve', { method: 'POST' });
    $('#ok').textContent = 'Approved "' + r.name + '" at ' + r.venue_name + ' on ' + r.date +
                           '. It’s on the calendar now.';
  }

  async function saveSubmission(id, thenApprove) {
    const s = SUBMISSIONS.find((x) => x.id === id);
    if (!s) return;
    $('#err').textContent = '';
    $('#ok').textContent = '';
    try {
      await api('/admin/api/submissions/' + id, {
        method: 'PUT', body: JSON.stringify(submissionBodyFromEditor(s)),
      });
      if (thenApprove) await approveRequest(id);
      else $('#ok').textContent = 'Saved. It’s still waiting for approval.';
      editing = null;
    } catch (e) {
      // The editor stays open on failure — a refused approval (already on the calendar,
      // a venue name now taken) is exactly when the admin needs to change something.
      showError(e);
    }
    await afterSubmissionChange();
  }

  async function approveSubmission(id) {
    const s = SUBMISSIONS.find((x) => x.id === id);
    if (!s) return;
    let msg = 'Approve "' + s.name + '" on ' + s.date + '?\\n\\nIt goes on the public calendar straight away.';
    if (!s.venue_id && s.new_venue_name) {
      msg += '\\n\\nThis also creates the venue "' + s.new_venue_name + '"' +
             (s.new_venue_city ? ' (' + s.new_venue_city + ')' : '') +
             '. If it’s already listed under another name, use review to pick that one instead.';
    }
    if (!confirm(msg)) return;
    $('#err').textContent = '';
    $('#ok').textContent = '';
    try {
      await approveRequest(id);
      if (editing && editing.kind === 'submission' && editing.id === id) editing = null;
    } catch (e) {
      showError(e);
    }
    await afterSubmissionChange();
  }

  async function rejectSubmission(id) {
    const s = SUBMISSIONS.find((x) => x.id === id);
    if (!s) return;
    if (!confirm('Reject "' + s.name + '"?\\n\\nIt won’t go on the calendar, and ' +
                 s.submitted_by + ' will see it marked rejected.')) return;
    $('#err').textContent = '';
    $('#ok').textContent = '';
    try {
      await api('/admin/api/submissions/' + id + '/reject', { method: 'POST' });
      $('#ok').textContent = 'Rejected "' + s.name + '".';
      if (editing && editing.kind === 'submission' && editing.id === id) editing = null;
    } catch (e) {
      showError(e);
    }
    await afterSubmissionChange();
  }

  function fieldValue(id) {
    const el = $(id);
    const v = (el.value || '').trim();
    return v === '' ? null : v;
  }

  async function submitEvent(ev) {
    ev.preventDefault();
    $('#err').textContent = '';
    $('#ok').textContent = '';
    const btn = $('#fSubmit');
    btn.disabled = true;
    try {
      let venueId = $('#fVenue').value;

      // Creating the promoter first, in its own request. Two writes rather than one
      // endpoint that does both: if the event is rejected — a clashing hash, a mistyped
      // year — the promoter still exists and is selected, so the admin fixes one field
      // and resubmits instead of retyping the venue as well.
      if (venueId === NEW_VENUE) {
        const created = await api('/admin/api/venues', {
          method: 'POST',
          body: JSON.stringify({
            name: fieldValue('#nvName'),
            city: fieldValue('#nvCity'),
            size_category: $('#nvSize').value,
            color: fieldValue('#nvColor'),
          }),
        });
        venueId = created.id;
        await loadVenues(venueId);
        $('#ok').textContent = 'Created ' + created.name + ' (' + created.color + ').';
      }

      const num = (id) => {
        const v = fieldValue(id);
        return v === null ? null : Number(v);
      };
      const created = await api('/admin/api/events', {
        method: 'POST',
        body: JSON.stringify({
          venue_id: Number(venueId),
          name: fieldValue('#fName'),
          date: fieldValue('#fDate'),
          artist: fieldValue('#fArtist'),
          support_artists: fieldValue('#fSupport'),
          doors_time: fieldValue('#fDoors'),
          show_time: fieldValue('#fShow'),
          ticket_url: fieldValue('#fUrl'),
          price_min: num('#fPriceMin'),
          price_max: num('#fPriceMax'),
          description: fieldValue('#fDesc'),
          genre: fieldValue('#fGenre'),
          age_restriction: fieldValue('#fAge'),
          is_live_music: $('#fLive').checked,
        }),
      });
      // Keep the venue and date, clear the rest. Adding several shows for one promoter on
      // one night, or a run of dates, is the common case; retyping the venue each time is
      // the friction that makes an admin batch them up and put it off.
      ['#fName', '#fArtist', '#fSupport', '#fDoors', '#fShow', '#fUrl',
       '#fPriceMin', '#fPriceMax', '#fDesc', '#fGenre', '#fAge'].forEach((id) => { $(id).value = ''; });
      $('#fLive').checked = true;
      $('#ok').textContent = 'Added "' + created.name + '" at ' + created.venue_name +
                             ' on ' + created.date + '. Venue and date kept for the next one.';
      await loadVenues(venueId);
      $('#fName').focus();
    } catch (e) {
      showError(e);
    } finally {
      btn.disabled = false;
    }
  }

  function setView(v) {
    state.view = v;
    $('#keys').classList.toggle('hidden', v !== 'keys');
    // A key on screen is cleared as soon as the admin leaves the tab: it must not sit in
    // the page waiting to be seen by whoever looks next.
    if (v !== 'keys') clearNewKey();
    document.querySelectorAll('.fbtn[data-v]').forEach((b) => b.classList.toggle('on', b.dataset.v === v));
    $('#queueControls').classList.toggle('hidden', v !== 'queue');
    $('#queueTable').classList.toggle('hidden', v !== 'queue');
    $('#dupeControls').classList.toggle('hidden', v !== 'duplicates');
    $('#dupes').classList.toggle('hidden', v !== 'duplicates');
    $('#add').classList.toggle('hidden', v !== 'add');
    syncSelection();
    $('#err').textContent = '';
    $('#ok').textContent = '';
    reload();
  }

  function toggleDupeFuture() {
    state.dupeFutureOnly = !state.dupeFutureOnly;
    $('#dupeFutureBtn').classList.toggle('on', state.dupeFutureOnly);
    $('#dupeFutureBtn').setAttribute('aria-pressed', state.dupeFutureOnly ? 'true' : 'false');
    loadDuplicates();
  }

  // Single entry point so an action can refresh whichever view is open without each
  // handler having to know which one that is. absorb/unfold are reachable from both.
  // Its own catch covers a failure to *load*; a failed action is caught in foldAction,
  // which never gets here.
  async function reload() {
    try {
      if (state.view === 'duplicates') await loadDuplicates();
      else if (state.view === 'keys') await loadKeys();
      // The add form is loaded, not reloaded: refetching venues on every action would
      // reset the dropdown mid-typing. loadVenues() is called explicitly after a write.
      else if (state.view === 'add') {
        await loadVenues($('#fVenue').value || null);
        await loadManualLists();
      }
      else await load();
    } catch (e) {
      showError(e);
    }
  }

  // --- Partner API keys (#62) ---
  function fmtDay(iso) { return iso ? iso.slice(0, 10) : ''; }

  function keyRow(k) {
    const revoked = !!k.revoked_at;
    const status = revoked
      ? '<span class="b revoked">revoked</span><div class="sub">' + esc(fmtDay(k.revoked_at)) +
        (k.revoked_by ? ' by ' + esc(k.revoked_by) : '') + '</div>'
      : '<span class="b active">active</span>' +
        (k.last_used_at ? '<div class="sub">last used ' + esc(fmtDay(k.last_used_at)) + '</div>' : '<div class="sub">never used</div>');
    const limits = revoked
      ? k.daily_limit + '/day · ' + k.minute_limit + '/min'
      : '<input id="kd' + k.id + '" type="number" min="1" value="' + k.daily_limit + '" aria-label="requests per day"> /day<br>' +
        '<input id="km' + k.id + '" type="number" min="1" value="' + k.minute_limit + '" aria-label="requests per minute"> /min';
    const actions = revoked ? '' :
      '<button onclick="saveLimits(' + k.id + ')">save limits</button>' +
      '<button class="danger" onclick="revokeKey(' + k.id + ', ' + esc(JSON.stringify(k.partner_name)) + ', ' + esc(JSON.stringify(k.prefix)) + ')">revoke</button>';
    return '<tr class="' + (revoked ? 'revoked' : '') + '">' +
      '<td>' + esc(k.partner_name) +
        (k.contact ? '<div class="sub">' + esc(k.contact) + '</div>' : '') +
        (k.note ? '<div class="sub">' + esc(k.note) + '</div>' : '') +
        '<div class="sub">made ' + esc(fmtDay(k.created_at)) + (k.created_by ? ' by ' + esc(k.created_by) : '') + '</div></td>' +
      '<td><code>' + esc(k.prefix) + '…</code></td>' +
      '<td>' + status + '</td>' +
      '<td class="num">' + k.requests_today.toLocaleString() + '</td>' +
      '<td class="num">' + k.requests_30_days.toLocaleString() + '</td>' +
      '<td class="actions">' + limits + '</td>' +
      '<td class="actions">' + actions + '</td></tr>';
  }

  async function loadKeys() {
    const data = await api('/admin/api/keys');
    $('#keyBody').innerHTML = data.keys.length
      ? data.keys.map(keyRow).join('')
      : '<tr><td colspan="7" class="empty">No keys yet.</td></tr>';
  }

  function clearNewKey() {
    const box = $('#newKey');
    if (!box) return;
    box.innerHTML = '';
    box.classList.add('hidden');
  }

  function showNewKey(k) {
    const box = $('#newKey');
    box.innerHTML =
      '<p><b>Key for ' + esc(k.partner_name) + '</b></p>' +
      '<div class="kv"><code id="newKeyValue">' + esc(k.key) + '</code>' +
      '<button class="link" onclick="copyNewKey()" id="copyKeyBtn">copy</button></div>' +
      '<p class="warn">Copy it now. It won’t be shown again, and leaving this tab clears it.</p>' +
      '<p>Send it to the partner privately. They use it as <code>Authorization: Bearer &lt;key&gt;</code>.</p>' +
      '<button class="link" onclick="clearNewKey()">done, hide it</button>';
    box.classList.remove('hidden');
  }

  async function copyNewKey() {
    const el = $('#newKeyValue');
    if (!el) return;
    try {
      await navigator.clipboard.writeText(el.textContent);
      $('#copyKeyBtn').textContent = 'copied';
    } catch (_) {
      // Clipboard access can be refused; the code is user-select:all, so a click selects it.
      $('#copyKeyBtn').textContent = 'select and copy';
    }
  }

  async function createKey(ev) {
    ev.preventDefault();
    $('#err').textContent = '';
    $('#ok').textContent = '';
    clearNewKey();
    const btn = $('#kSubmit');
    btn.disabled = true;
    try {
      const k = await api('/admin/api/keys', { method: 'POST', body: JSON.stringify({
        partner_name: $('#kName').value.trim(),
        contact: $('#kContact').value.trim() || null,
        note: $('#kNote').value.trim() || null,
        daily_limit: parseInt($('#kDaily').value, 10),
        minute_limit: parseInt($('#kMinute').value, 10),
      }) });
      showNewKey(k);
      $('#keyForm').reset();
      await loadKeys();
    } catch (e) {
      showError(e);
    } finally {
      btn.disabled = false;
    }
  }

  async function revokeKey(id, name, prefix) {
    if (!confirm('Revoke ' + name + '’s key ' + prefix + '…? It stops working on their next request, and can’t be undone.')) return;
    $('#err').textContent = '';
    clearNewKey();
    try {
      await api('/admin/api/keys/' + id + '/revoke', { method: 'POST' });
      $('#ok').textContent = 'Revoked ' + name + '’s key ' + prefix + '….';
      await loadKeys();
    } catch (e) {
      showError(e);
    }
  }

  async function saveLimits(id) {
    $('#err').textContent = '';
    try {
      const k = await api('/admin/api/keys/' + id + '/limits', { method: 'POST', body: JSON.stringify({
        daily_limit: parseInt($('#kd' + id).value, 10),
        minute_limit: parseInt($('#km' + id).value, 10),
      }) });
      $('#ok').textContent = 'Limits saved for ' + k.partner_name + ': ' + k.daily_limit + '/day, ' + k.minute_limit + '/min.';
      await loadKeys();
    } catch (e) {
      showError(e);
    }
  }

  async function ov(id, isLive) {
    await api('/admin/api/events/' + id + '/override', { method: 'POST', body: JSON.stringify({ is_live_music: isLive }) });
    load();
  }
  async function clearOv(id) {
    await api('/admin/api/events/' + id + '/clear-override', { method: 'POST' });
    load();
  }
  async function series(eventId, isLive) {
    await api('/admin/api/series', { method: 'POST', body: JSON.stringify({ event_id: eventId, is_live_music: isLive }) });
    load();
  }
  async function delSeries(id) {
    await api('/admin/api/series/' + id, { method: 'DELETE' });
    load();
  }
  function setFilter(f) {
    state.filter = f;
    // Only the data-f buttons are a radio group; the future-only toggle is
    // independent and must not be cleared when the classification filter changes.
    document.querySelectorAll('.fbtn[data-f]').forEach((b) => b.classList.toggle('on', b.dataset.f === f));
    load();
  }

  function toggleFuture() {
    state.futureOnly = !state.futureOnly;
    $('#futureBtn').classList.toggle('on', state.futureOnly);
    $('#futureBtn').setAttribute('aria-pressed', state.futureOnly ? 'true' : 'false');
    load();
  }

  function toggleApproved() {
    state.showApproved = !state.showApproved;
    $('#approvedBtn').classList.toggle('on', state.showApproved);
    $('#approvedBtn').setAttribute('aria-pressed', state.showApproved ? 'true' : 'false');
    load();
  }

  async function approve(id, isSeries) {
    await api('/admin/api/events/' + id + '/approve?series=' + (isSeries ? 'true' : 'false'), { method: 'POST' });
    load();
  }
  async function unapprove(id, isSeries) {
    await api('/admin/api/events/' + id + '/unapprove?series=' + (isSeries ? 'true' : 'false'), { method: 'POST' });
    load();
  }
  // Panel toggles. Reflect open/closed on the button itself, so each reads as a
  // toggle rather than a one-way action and it's obvious how to dismiss it. The two
  // panels are mutually exclusive — opening one closes the other.
  function setPanel(panelId, btnId, shown) {
    $(panelId).classList.toggle('hidden', !shown);
    $(btnId).classList.toggle('on', shown);
    $(btnId).setAttribute('aria-expanded', shown ? 'true' : 'false');
  }

  async function showRules() {
    if (!RULES) RULES = await api('/admin/api/rules');
    $('#rules').textContent = JSON.stringify(RULES, null, 2);
    const shown = $('#rules').classList.contains('hidden');
    setPanel('#rules', '#rulesBtn', shown);
    if (shown) setPanel('#help', '#helpBtn', false);
  }

  function showHelp() {
    const shown = $('#help').classList.contains('hidden');
    setPanel('#help', '#helpBtn', shown);
    if (shown) setPanel('#rules', '#rulesBtn', false);
  }

  let t;
  document.addEventListener('DOMContentLoaded', () => {
    $('#search').addEventListener('input', (e) => {
      clearTimeout(t);
      t = setTimeout(() => { state.search = e.target.value.trim(); load(); }, 300);
    });
    reload();
    refreshPendingCount();
  });
</script>
</body></html>
"""
