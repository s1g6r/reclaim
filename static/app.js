/* Reclaim frontend — vanilla JS single-page app.
   Modes: Families (Find, Report) · Front office (Intake, Matches, Manage, Outbox) */
"use strict";

const state = {
  role: "parent",
  tab: "find",
  meta: { school: "", categories: [], colors: [], pickup_location: "" },
  searchQ: "",
  searchCat: "",
  intake: null, // { token, analysis, previewUrl }
};

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = "Something went wrong.";
    try { msg = (await res.json()).detail || msg; } catch (_) {}
    throw new Error(msg);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("json") ? res.json() : res.text();
}

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), 3400);
}

/* ---------------- tabs & routing ---------------- */
const TABS = {
  parent: [
    { id: "find", label: "Find an item" },
    { id: "report", label: "Report lost" },
  ],
  office: [
    { id: "intake", label: "Intake" },
    { id: "matches", label: "Matches" },
    { id: "manage", label: "Manage items" },
    { id: "outbox", label: "Outbox" },
  ],
};

function setRole(role) {
  state.role = role;
  state.tab = TABS[role][0].id;
  $("#role-parent").classList.toggle("active", role === "parent");
  $("#role-office").classList.toggle("active", role === "office");
  $("#role-parent").setAttribute("aria-selected", role === "parent");
  $("#role-office").setAttribute("aria-selected", role === "office");
  renderTabs();
  render();
}

function renderTabs() {
  $("#tabs").innerHTML = TABS[state.role]
    .map((t) => `<button class="tab ${state.tab === t.id ? "active" : ""}" data-tab="${t.id}">${t.label}</button>`)
    .join("");
  document.querySelectorAll(".tab").forEach((b) =>
    b.addEventListener("click", () => { state.tab = b.dataset.tab; renderTabs(); render(); })
  );
}

function render() {
  const v = $("#view");
  v.innerHTML = "";
  ({ find: viewFind, report: viewReport, intake: viewIntake, matches: viewMatches, manage: viewManage, outbox: viewOutbox }[state.tab])(v);
}

/* ---------------- shared: item cards ---------------- */
function itemCard(it, { office = false } = {}) {
  const colors = (it.colors || []).join(", ");
  const days = it.days_ago === 0 ? "today" : it.days_ago === 1 ? "yesterday" : `${it.days_ago} days ago`;
  const statusLabel = { unclaimed: "In the bin", matched: "Match found", claimed: "Claimed", picked_up: "Back home", expiring: "Last call", donated: "Donated" }[it.status] || it.status;
  return `
  <article class="tagcard">
    <img class="photo" src="${esc(it.photo_url)}" alt="${esc(colors)} ${esc(it.category)}" loading="lazy" />
    <div class="ticketno">${esc(it.ticket)}</div>
    <div class="title">${esc(colors)} ${esc(it.category)}</div>
    <div class="meta">Logged ${days}${office && it.bin_location ? ` · bin ${esc(it.bin_location)}` : ""}</div>
    <div class="badges">
      <span class="badge status-${esc(it.status)}">${statusLabel}</span>
      ${it.has_name_tag ? `<span class="badge nametag">name on tag — ask at office</span>` : ""}
      ${office && it.ocr_name ? `<span class="badge nametag">tag: ${esc(it.ocr_name)}</span>` : ""}
    </div>
    <div class="actions">
      ${!office && ["unclaimed", "matched", "expiring"].includes(it.status)
        ? `<button class="btn btn-primary btn-small" data-claim="${it.id}" data-desc="${esc(colors)} ${esc(it.category)}">This is mine</button>` : ""}
      ${office && it.status === "claimed"
        ? `<div style="font-size:12.5px;color:var(--muted)">Claimed by <b>${esc(it.claimed_by_name)}</b> — “${esc(it.claim_detail)}”</div>` : ""}
      ${office && ["claimed", "matched"].includes(it.status)
        ? `<button class="btn btn-chalk btn-small" data-pickup="${it.id}">Mark picked up</button>` : ""}
    </div>
  </article>`;
}

function bindItemActions(container, refresh) {
  container.querySelectorAll("[data-claim]").forEach((b) =>
    b.addEventListener("click", () => claimModal(b.dataset.claim, b.dataset.desc, refresh))
  );
  container.querySelectorAll("[data-pickup]").forEach((b) =>
    b.addEventListener("click", async () => {
      await api(`/api/items/${b.dataset.pickup}/pickup`, { method: "POST" });
      toast("Marked picked up. One less thing in the bin.");
      refresh();
    })
  );
}

/* ---------------- Families: Find ---------------- */
async function viewFind(v) {
  v.innerHTML = `
    <div class="hero">
      <h1>Lost something?<br/>It’s probably <em>in the bin.</em></h1>
      <p>Everything in ${esc(state.meta.school)}’s lost &amp; found, photographed and searchable. Names on tags stay private — staff check them at pickup.</p>
    </div>
    <div class="searchbar">
      <input id="search-q" type="search" placeholder="Try “blue water bottle” or “green hoodie”" value="${esc(state.searchQ)}" aria-label="Search found items" />
      <button class="btn btn-primary" id="search-go">Search</button>
    </div>
    <div class="chips" id="cat-chips"></div>
    <div class="grid" id="results"><div class="empty">Loading the bin…</div></div>`;

  $("#cat-chips").innerHTML =
    `<button class="chip ${!state.searchCat ? "active" : ""}" data-cat="">Everything</button>` +
    state.meta.categories.map((c) => `<button class="chip ${state.searchCat === c ? "active" : ""}" data-cat="${esc(c)}">${esc(c)}</button>`).join("");
  document.querySelectorAll("#cat-chips .chip").forEach((b) =>
    b.addEventListener("click", () => { state.searchCat = b.dataset.cat; viewFind(v); })
  );
  const run = () => { state.searchQ = $("#search-q").value; loadResults(); };
  $("#search-go").addEventListener("click", run);
  $("#search-q").addEventListener("keydown", (e) => e.key === "Enter" && run());

  async function loadResults() {
    const params = new URLSearchParams();
    if (state.searchQ) params.set("q", state.searchQ);
    if (state.searchCat) params.set("category", state.searchCat);
    const items = await api(`/api/items?${params}`);
    const grid = $("#results");
    grid.innerHTML = items.length
      ? items.map((it) => itemCard(it)).join("")
      : `<div class="empty" style="grid-column:1/-1"><strong>Nothing matches yet.</strong><br/>File a lost-item report and we’ll email you the moment it turns up.</div>`;
    bindItemActions(grid, loadResults);
  }
  loadResults();
}

function claimModal(itemId, desc, refresh) {
  const root = $("#modal-root");
  root.innerHTML = `
  <div class="modal-backdrop">
    <div class="modal" role="dialog" aria-modal="true" aria-label="Claim item">
      <h3>Claim: ${esc(desc)}</h3>
      <p class="sub">To keep claims honest, tell us one detail that isn’t visible in the photo — staff verify it at pickup.</p>
      <div class="field"><label for="cl-name">Your name</label><input id="cl-name" autocomplete="name" /></div>
      <div class="field"><label for="cl-email">Email</label><input id="cl-email" type="email" autocomplete="email" /></div>
      <div class="field"><label for="cl-detail">Identifying detail</label>
        <input id="cl-detail" placeholder="e.g. sticker of a shark inside the lid" />
        <div class="hint">A name written inside, a keychain, a stain — anything only the owner would know.</div>
      </div>
      <div style="display:flex;gap:8px;justify-content:flex-end">
        <button class="btn btn-ghost" id="cl-cancel">Cancel</button>
        <button class="btn btn-primary" id="cl-go">Claim it</button>
      </div>
    </div>
  </div>`;
  $("#cl-cancel").addEventListener("click", () => (root.innerHTML = ""));
  $("#cl-go").addEventListener("click", async () => {
    try {
      const r = await api(`/api/items/${itemId}/claim`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: $("#cl-name").value, email: $("#cl-email").value, detail: $("#cl-detail").value }),
      });
      root.innerHTML = "";
      toast(`Claimed! Pick it up at the ${r.pickup_location}${r.bin ? `, bin ${r.bin}` : ""}. Ticket ${r.ticket}.`);
      refresh();
    } catch (e) { toast(e.message); }
  });
}

/* ---------------- Families: Report ---------------- */
function colorPicker(id, selected = []) {
  return `<div class="color-picks" id="${id}">` +
    state.meta.colors.filter((c) => c !== "multicolor").map((c) =>
      `<button type="button" class="color-pick ${selected.includes(c) ? "active" : ""}" data-color="${esc(c)}">${esc(c)}</button>`
    ).join("") + `</div>`;
}
function bindColorPicker(id) {
  document.querySelectorAll(`#${id} .color-pick`).forEach((b) =>
    b.addEventListener("click", () => b.classList.toggle("active"))
  );
}
const pickedColors = (id) => [...document.querySelectorAll(`#${id} .color-pick.active`)].map((b) => b.dataset.color);

function viewReport(v) {
  v.innerHTML = `
    <h2 class="section-head">Report a lost item</h2>
    <p class="section-sub">Thirty seconds now, and Reclaim emails you the moment anything matching is logged — including instantly if your child’s name turns up on a tag.</p>
    <div class="panel">
      <div class="field"><label for="rp-name">Your name</label><input id="rp-name" autocomplete="name" /></div>
      <div class="field"><label for="rp-email">Email for alerts</label><input id="rp-email" type="email" autocomplete="email" /></div>
      <div class="field"><label for="rp-child">Child’s name <span style="font-weight:400;color:var(--muted)">(as written on labels)</span></label>
        <input id="rp-child" placeholder="e.g. Alex Carter" />
        <div class="hint">Used only to match against names found on tags. Never shown publicly.</div>
      </div>
      <div class="field"><label for="rp-cat">What kind of item?</label>
        <select id="rp-cat">${state.meta.categories.map((c) => `<option>${esc(c)}</option>`).join("")}</select>
      </div>
      <div class="field"><label>Colors</label>${colorPicker("rp-colors")}</div>
      <div class="field"><label for="rp-desc">Anything else that helps</label>
        <textarea id="rp-desc" rows="2" placeholder="e.g. Patagonia fleece, youth M, zipper pull missing"></textarea>
      </div>
      <button class="btn btn-primary" id="rp-go">Start watching for it</button>
    </div>`;
  bindColorPicker("rp-colors");
  $("#rp-go").addEventListener("click", async () => {
    try {
      const r = await api("/api/reports", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          parent_name: $("#rp-name").value, parent_email: $("#rp-email").value,
          child_name: $("#rp-child").value, category: $("#rp-cat").value,
          colors: pickedColors("rp-colors"), description: $("#rp-desc").value,
        }),
      });
      if (r.matches_found > 0) {
        const name = r.match_types.includes("name");
        toast(name ? "Instant match! An item with that name is already in the bin — check your email."
                   : `Good news — ${r.matches_found} possible match${r.matches_found > 1 ? "es" : ""} already in the bin. Check your email.`);
      } else {
        toast("Report filed. We’ll email you the moment something matching is scanned in.");
      }
      state.tab = "find"; renderTabs(); render();
    } catch (e) { toast(e.message); }
  });
}

/* ---------------- Office: Intake ---------------- */
function viewIntake(v) {
  if (!state.intake) {
    v.innerHTML = `
      <h2 class="section-head">Log a found item</h2>
      <p class="section-sub">Lay the item on the mat, snap one photo. The model prefills the details — you confirm in one tap.</p>
      <label class="dropzone" style="display:block;cursor:pointer">
        <input id="intake-file" type="file" accept="image/*" capture="environment" style="display:none" />
        <div style="font-size:38px">📸</div>
        <strong>Tap to photograph the item</strong><br/>or choose a photo
      </label>`;
    $("#intake-file").addEventListener("change", onIntakePhoto);
    return;
  }

  const { analysis, previewUrl } = state.intake;
  const conf = Math.round(analysis.category_confidence * 100);
  v.innerHTML = `
    <h2 class="section-head">Confirm the details</h2>
    ${analysis.is_placeholder ? `
      <div class="model-banner"><strong>Placeholder model.</strong> These predictions are stand-ins until the trained model is plugged in (app/ml/interface.py). Colors are real; category is a guess — please correct it. Every correction you make is logged as training data.</div>` : ""}
    <div class="panel">
      <img class="preview" src="${previewUrl}" alt="Item photo" />
      <div class="field"><label for="in-cat">Category <span class="confidence">model: ${conf}%${analysis.needs_confirmation ? " — please confirm" : ""}</span></label>
        <select id="in-cat">${state.meta.categories.map((c) => `<option ${c === analysis.category ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
      </div>
      <div class="field"><label>Colors <span class="confidence">model’s picks pre-selected</span></label>${colorPicker("in-colors", analysis.colors)}</div>
      <div class="field"><label for="in-name">Name on tag <span style="font-weight:400;color:var(--muted)">(if any — check collars &amp; lids)</span></label>
        <input id="in-name" value="${esc(analysis.ocr_name)}" placeholder="e.g. Alex C" />
        <div class="hint">A name here triggers an instant private alert if a family reported it. Never shown publicly.</div>
      </div>
      <div class="field"><label for="in-bin">Bin</label>
        <select id="in-bin"><option>1</option><option>2</option><option>3</option><option>4</option></select>
      </div>
      <div class="field"><label for="in-notes">Notes <span style="font-weight:400;color:var(--muted)">(optional)</span></label>
        <input id="in-notes" placeholder="e.g. smudge on right sleeve" />
      </div>
      <div style="display:flex;gap:8px">
        <button class="btn btn-ghost" id="in-retake">Retake</button>
        <button class="btn btn-primary" id="in-save" style="flex:1">Save &amp; run matcher</button>
      </div>
    </div>`;
  bindColorPicker("in-colors");
  $("#in-retake").addEventListener("click", () => { state.intake = null; render(); });
  $("#in-save").addEventListener("click", async () => {
    try {
      const r = await api("/api/intake/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          photo_token: state.intake.token,
          category: $("#in-cat").value,
          colors: pickedColors("in-colors"),
          ocr_name: $("#in-name").value,
          bin_location: $("#in-bin").value,
          notes: $("#in-notes").value,
          predicted_category: analysis.category,
          predicted_colors: analysis.colors,
          predicted_ocr_name: analysis.ocr_name,
        }),
      });
      state.intake = null;
      if (r.matches_created > 0) {
        toast(r.match_types.includes("name")
          ? `Saved ${r.item.ticket} — NAME MATCH! The family has been notified.`
          : `Saved ${r.item.ticket} — ${r.matches_created} possible match${r.matches_created > 1 ? "es" : ""} sent to families.`);
      } else {
        toast(`Saved ${r.item.ticket}. It’s in the catalog and the matcher is watching.`);
      }
      render();
    } catch (e) { toast(e.message); }
  });
}

async function onIntakePhoto(e) {
  const file = e.target.files[0];
  if (!file) return;
  toast("Analyzing…");
  const fd = new FormData();
  fd.append("photo", file);
  try {
    const analysis = await api("/api/intake/analyze", { method: "POST", body: fd });
    state.intake = { token: analysis.photo_token, analysis, previewUrl: URL.createObjectURL(file) };
    render();
  } catch (err) { toast(err.message); }
}

/* ---------------- Office: Matches ---------------- */
async function viewMatches(v) {
  v.innerHTML = `<h2 class="section-head">Matches</h2>
    <p class="section-sub">Name matches are near-certain; visual matches need a human eye. Families were emailed when each match was created.</p>
    <div id="match-list">Loading…</div>`;
  const matches = await api("/api/matches");
  const list = $("#match-list");
  list.innerHTML = matches.length ? matches.map((m) => `
    <div class="matchrow">
      <img src="${esc(m.item.photo_url)}" alt="" />
      <div class="body">
        <span class="matchtype ${m.match_type}">${m.match_type === "name" ? "NAME MATCH" : "VISUAL MATCH"} · ${Math.round(m.score * 100)}%</span>
        <h4>${esc(m.item.ticket)}: ${esc((m.item.colors || []).join(", "))} ${esc(m.item.category)}${m.item.ocr_name ? ` — tag “${esc(m.item.ocr_name)}”` : ""}</h4>
        <p>Reported by <b>${esc(m.report.parent_name)}</b>${m.report.child_name ? ` for ${esc(m.report.child_name)}` : ""}: “${esc(m.report.description || m.report.category)}” · status: ${esc(m.status)}</p>
      </div>
      <div style="display:flex;flex-direction:column;gap:6px">
        ${["matched", "claimed"].includes(m.item.status) ? `<button class="btn btn-chalk btn-small" data-pickup="${m.item.id}">Picked up</button>` : ""}
        ${m.status === "pending" ? `<button class="btn btn-ghost btn-small" data-dismiss="${m.id}">Not a match</button>` : ""}
      </div>
    </div>`).join("")
    : `<div class="empty"><strong>No matches yet.</strong><br/>They appear here the moment intake scans something a family reported.</div>`;
  bindItemActions(list, () => viewMatches(v));
  list.querySelectorAll("[data-dismiss]").forEach((b) =>
    b.addEventListener("click", async () => {
      await api(`/api/matches/${b.dataset.dismiss}/dismiss`, { method: "POST" });
      toast("Dismissed — item returned to the open catalog.");
      viewMatches(v);
    })
  );
}

/* ---------------- Office: Manage ---------------- */
async function viewManage(v) {
  const stats = await api("/api/admin/stats");
  v.innerHTML = `
    <div class="stats">
      <div class="stat"><div class="num">${stats.unclaimed}</div><div class="lbl">in the bin</div></div>
      <div class="stat"><div class="num">${stats.matched}</div><div class="lbl">matched / claimed</div></div>
      <div class="stat"><div class="num">${stats.returned}</div><div class="lbl">returned home</div></div>
      <div class="stat alt"><div class="num">${stats.expiring}</div><div class="lbl">last call</div></div>
      <div class="stat alt"><div class="num">${stats.corrections_logged}</div><div class="lbl">training corrections</div></div>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px">
      <button class="btn btn-ghost btn-small" id="mg-expire">Flag items older than 30 days</button>
      <a class="btn btn-ghost btn-small" href="/api/admin/donation-manifest" download="donation-manifest.csv" style="text-decoration:none;display:inline-flex;align-items:center">Download donation manifest</a>
      <a class="btn btn-ghost btn-small" href="/api/admin/corrections" target="_blank" style="text-decoration:none;display:inline-flex;align-items:center">View correction log (training data)</a>
    </div>
    <div class="grid" id="mg-grid">Loading…</div>`;
  $("#mg-expire").addEventListener("click", async () => {
    const r = await api("/api/admin/expire", { method: "POST" });
    toast(r.flagged ? `${r.flagged} item(s) flagged for last call.` : "Nothing old enough to flag.");
    viewManage(v);
  });
  const items = await api("/api/items?office=true");
  const grid = $("#mg-grid");
  grid.innerHTML = items.length ? items.map((it) => itemCard(it, { office: true })).join("")
    : `<div class="empty" style="grid-column:1/-1"><strong>The bin is empty.</strong><br/>Either it’s the first week of school or this app is working.</div>`;
  bindItemActions(grid, () => viewManage(v));
}

/* ---------------- Office: Outbox ---------------- */
async function viewOutbox(v) {
  v.innerHTML = `<h2 class="section-head">Outbox</h2>
    <p class="section-sub">Every email Reclaim has sent to families. (In this build they land here instead of an inbox — wire up SMTP or a provider in production.)</p>
    <div id="mail-list">Loading…</div>`;
  const mail = await api("/api/notifications");
  $("#mail-list").innerHTML = mail.length ? mail.map((n) => `
    <div class="mailrow">
      <div class="to">to: ${esc(n.recipient)} · ${new Date(n.created_at).toLocaleString()}</div>
      <div class="subj">${esc(n.subject)}</div>
      <pre>${esc(n.body)}</pre>
    </div>`).join("")
    : `<div class="empty"><strong>No mail yet.</strong><br/>Notifications appear here when the matcher fires or a claim comes in.</div>`;
}

/* ---------------- boot ---------------- */
async function boot() {
  state.meta = await api("/api/meta");
  $("#school-name").textContent = state.meta.school;
  $("#role-parent").addEventListener("click", () => setRole("parent"));
  $("#role-office").addEventListener("click", () => setRole("office"));
  renderTabs();
  render();
}
boot().catch((e) => toast(e.message));
