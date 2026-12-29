"use strict";
const $ = s => document.querySelector(s), main = $("#main");
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
let lib = null, leave = null, turn = 0, poll = 0;

async function api(path, body) {
  const r = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401) gate();
    throw new Error(d.error || "The server didn't answer properly");
  }
  return d;
}
let tt;
function toast(m) { $("#toast").textContent = m; clearTimeout(tt); tt = setTimeout(() => $("#toast").textContent = "", 4000); }
const act = fn => async e => { e?.preventDefault?.(); try { await fn(e); } catch (x) { toast(x.message); } };
const time = s => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? `${h}h ${m}m` : m ? `${m} min` : `${s} sec`; };
const clock = s => { s = Math.floor(s || 0); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
const size = b => b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : Math.max(1, Math.round(b / 1e6)) + " MB";
const code = e => `Season ${e.season}` + (e.part ? `, Part ${e.part}` : "") + `, Episode ${e.episode}`;
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const status = p => p ? `<span class="st ${p.status}">${{blocked: "Blocked in India", running: "Running", unknown: "Status not confirmed"}[p.status]}</span>` : "";
const cover = s => s.poster ? `<div class="cover pic"><img src="/poster/${s.id}?v=${s.poster}" alt="Poster for ${esc(s.title)}" loading="lazy"></div>` : `<div class="cover c${s.id % 6}"><div>${esc(s.title)}</div><span>${esc([s.platform, s.year].filter(Boolean).join(", "))}</span></div>`;
const card = s => `<a class="card" href="#/series/${s.id}">${cover(s)}<div class="name">${esc(s.title)}</div>
  <small>${s.episodes ? plural(s.episodes, "episode") + (s.missing ? `, ${s.missing} missing` : "") : "No files yet"}</small></a>`;

async function gate() {
  leave?.(); leave = null; turn++; clearTimeout(poll);
  $("#bar").hidden = true;
  const s = await (await fetch("/api/status")).json();
  if (s.in) return start();
  main.innerHTML = `<div class="gate"><h1>Hawas</h1><p class="dim">${s.setup ? "Adults only. Choose a password to protect this library." : "Adults only. Enter your password."}</p>
    <form><label>Password<input type="password" name="p" required minlength="${s.setup ? 8 : 1}" autocomplete="${s.setup ? "new" : "current"}-password"></label>
    <button class="main">${s.setup ? "Set password" : "Sign in"}</button></form></div>`;
  $("form").onsubmit = act(async e => { await api(s.setup ? "/api/setup" : "/api/login", {password: e.target.p.value}); start(); });
  $("form input").focus();
}
function start() { $("#bar").hidden = false; go(); }

async function go() {
  leave?.(); leave = null; clearTimeout(poll);
  const me = ++turn, [, view = "", id] = (location.hash || "#/").split("/");
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("on", a.getAttribute("href") === "#/" + view));
  try {
    lib = await api("/api/library");
    $("#count").textContent = lib.review || "";
    const html = await ({"": home, catalogue, platforms, review, series, play, edit, settings}[view] || home)(id);
    if (me !== turn) { return; }
    main.innerHTML = html.html; html.ready?.(); window.scrollTo(0, 0);
  } catch (e) { if (me === turn && !$("#bar").hidden) main.innerHTML = `<h1>Couldn't open this page</h1><p>${esc(e.message)}</p><a class="btn" href="#/">Back to library</a>`; }
}

function home() {
  const mine = lib.series.filter(s => s.episodes), sc = lib.scan;
  return {html: `<div class="row head"><div><h1>Library</h1><small id="scan">${esc(sc.message)}</small></div>
    <div class="row"><button id="go">Scan folder</button><button id="out">Sign out</button></div></div>
    ${lib.review ? `<div class="note row head"><span>${plural(lib.review, "file")} need${lib.review === 1 ? "s" : ""} your help to sort.</span><a class="btn main" href="#/review">Review</a></div>` : ""}
    ${lib.continue.length ? `<h2>Continue watching</h2><div class="cont">${lib.continue.map(e => `<a href="#/play/${e.series_id}-${e.id}"><b>${esc(e.title)}</b><br><small>${code(e)}</small><div class="prog"><i style="width:${e.duration ? Math.min(100, e.pos / e.duration * 100) : 0}%"></i></div></a>`).join("")}</div>` : ""}
    ${mine.length ? `<h2>Your series</h2><div class="grid">${mine.map(card).join("")}</div>` : `<div class="note"><p><b>No sorted videos yet.</b></p><p>Put video files you have the rights to in the media folder, then scan. A name like <b>Gold Digger S01E02.mp4</b> sorts itself.</p></div>`}`,
  ready() {
    $("#go").onclick = act(async () => { await api("/api/scan", {}); $("#scan").textContent = "Scanning"; watch(); });
    $("#out").onclick = act(async () => { await api("/api/logout", {}); gate(); });
    if (sc.running) watch();
  }};
}
function watch() {
  clearTimeout(poll); const me = turn;
  poll = setTimeout(async () => {
    try {
      const l = await api("/api/library"); if (me !== turn) return;
      if (l.scan.running) { $("#scan").textContent = l.scan.message; watch(); } else go();
    } catch { if (me === turn) watch(); }
  }, 1500);
}

function catalogue() {
  const names = [...new Set(lib.series.map(s => s.platform).filter(Boolean))].sort();
  return {html: `<div class="row head"><div><h1>Catalogue</h1><small>${plural(lib.series.length, "series").replace("seriess", "series")}, with or without files</small></div><a class="btn" href="#/edit/new">Add series</a></div>
    <div class="tools"><input id="q" type="search" placeholder="Search name, actor or genre" aria-label="Search">
    <select id="p" aria-label="Platform"><option value="">All platforms</option>${names.map(n => `<option>${esc(n)}</option>`).join("")}<option value="?">Platform not known</option></select>
    <select id="s" aria-label="Status"><option value="">Any status</option><option value="blocked">Blocked in India</option><option value="running">Running</option><option value="unknown">Not confirmed</option></select></div><div class="grid" id="list"></div>`,
  ready() {
    const draw = () => {
      const q = $("#q").value.toLowerCase().trim(), p = $("#p").value, st = $("#s").value;
      const hit = lib.series.filter(s => (!q || [s.title, s.actors, s.director, s.genres, s.plot, s.notes, s.platform].join(" ").toLowerCase().includes(q))
        && (!p || (p === "?" ? !s.platform : s.platform === p))
        && (!st || (lib.platforms.find(x => x.name === s.platform)?.status || "unknown") === st));
      $("#list").innerHTML = hit.map(card).join("") || `<p class="dim">Nothing matches. Try fewer filters.</p>`;
    };
    $("#q").oninput = $("#p").onchange = $("#s").onchange = draw; draw();
  }};
}

function platforms() {
  return {html: `<h1>Platforms</h1><p class="dim">Block status comes from government orders reported up to September 2026. Change a status here when you learn more.</p>
    <form id="add" class="row"><input name="n" placeholder="New platform name" aria-label="New platform name" required style="max-width:280px"><button>Add platform</button></form><br>
    ${lib.platforms.map((p, i) => `<div class="plat"><div><b>${esc(p.name)}</b><br>${status(p)}</div><small>${plural(lib.series.filter(s => s.platform === p.name).length, "series").replace("seriess", "series")}</small>
    <input data-d="${i}" value="${esc(p.detail)}" placeholder="Note" aria-label="Note for ${esc(p.name)}">
    <select data-s="${i}" aria-label="Status of ${esc(p.name)}">${[["unknown", "Not confirmed"], ["running", "Running"], ["blocked", "Blocked"]].map(([v, t]) => `<option value="${v}" ${p.status === v ? "selected" : ""}>${t}</option>`).join("")}</select></div>`).join("")}`,
  ready() {
    $("#add").onsubmit = act(async e => {
      const name = e.target.n.value.trim();
      if (lib.platforms.some(p => p.name.toLowerCase() === name.toLowerCase())) throw new Error("That platform is already listed");
      await api("/api/platform", {name, status: "unknown"}); go(); });
    const save = i => act(async () => { const p = lib.platforms[i];
      p.status = $(`[data-s="${i}"]`).value; p.detail = $(`[data-d="${i}"]`).value;
      await api("/api/platform", p); $(`[data-s="${i}"]`).closest(".plat").querySelector(".st").outerHTML = status(p); toast("Saved"); });
    main.querySelectorAll("[data-s]").forEach(x => x.onchange = save(x.dataset.s));
    main.querySelectorAll("[data-d]").forEach(x => x.onchange = save(x.dataset.d));
  }};
}

async function series(id) {
  const s = await api("/api/series/" + Number(id)), next = s.episodes.find(e => e.pos > 0 && !e.done) || s.episodes.find(e => !e.done) || s.episodes[0];
  let last = "";
  return {html: `<div class="show">${cover(s)}<div><h1>${esc(s.title)}</h1>
    <p class="dim">${esc([s.platform || "Platform not known", s.year].filter(Boolean).join(", "))} ${status(s.platform_info)}</p>
    ${s.plot ? `<p>${esc(s.plot)}</p>` : ""}${[["Cast", s.actors], ["Director", s.director], ["Genre", s.genres]].filter(x => x[1]).map(x => `<div><span class="dim">${x[0]}:</span> ${esc(x[1])}</div>`).join("")}${s.notes ? `<p class="dim" style="margin-top:12px">${esc(s.notes)}</p>` : "<br>"}
    <div class="row">${next ? `<a class="btn main" href="#/play/${s.id}-${next.id}">${next.pos ? "Continue" : "Play"} episode ${next.episode}</a>` : ""}<a class="btn" href="#/edit/${s.id}">Edit details</a></div>
    ${s.missing.length ? `<div class="note"><b>Missing:</b> ${esc(s.missing.join(", "))}</div>` : ""}
    ${s.episodes.map(e => { const h = `Season ${e.season}` + (e.part ? `, Part ${e.part}` : ""), t = h === last ? "" : `<h2>${h}</h2>`; last = h;
      return `${t}<div class="ep"><span class="n">${e.episode}</span><a href="#/play/${s.id}-${e.id}"><b>Episode ${e.episode}</b> <small>${[time(e.duration), e.height ? e.height + "p" : "", e.done ? "Watched" : e.pos ? "Stopped at " + clock(e.pos) : ""].filter(Boolean).join(", ")}</small>
      <div class="file">${esc(e.file)}</div></a><button data-back="${e.id}">Wrong match</button></div>
      ${e.copies.length > 1 ? `<div class="note"><b>${plural(e.copies.length - 1, "extra copy").replace("copys", "copies")}.</b> Playing the best one. Others:${e.copies.slice(1).map(c => `<div class="file">${esc(c.file)} (${c.height ? c.height + "p, " : ""}${size(c.size)})</div>`).join("")}</div>` : ""}`; }).join("") || `<div class="note">No files for this series yet.</div>`}</div></div>`,
  ready() { main.querySelectorAll("[data-back]").forEach(b => b.onclick = act(async () => { await api("/api/file-state", {id: b.dataset.back, state: "review"}); toast("Sent to Review"); go(); })); }};
}

function edit(id) {
  const s = lib.series.find(x => x.id === Number(id)) || {};
  return {html: `<h1>${s.id ? "Edit series" : "Add series"}</h1><form class="edit"><label>Name<input name="title" required value="${esc(s.title)}"></label>
    <label>Platform<input name="platform" list="pl" value="${esc(s.platform)}"></label><datalist id="pl">${lib.platforms.map(p => `<option value="${esc(p.name)}">`).join("")}</datalist>
    <label>Year<input name="year" value="${esc(s.year)}"></label><label>Cast<input name="actors" value="${esc(s.actors)}"></label>
    <label>Director<input name="director" value="${esc(s.director)}"></label><label>Genre<input name="genres" value="${esc(s.genres)}"></label>
    <label>Story<textarea name="plot" rows="3">${esc(s.plot)}</textarea></label><label>Notes<textarea name="notes" rows="3">${esc(s.notes)}</textarea></label>
    <div class="row"><button class="main">Save</button>${s.id ? `<button type="button" id="del">Remove from catalogue</button>` : ""}</div></form>
    ${s.id ? `<h2>Poster</h2><div class="row"><label class="btn" style="color:inherit">Choose picture<input id="pic" type="file" accept="image/*" hidden></label>${s.episodes ? `<button id="frame">Use a scene from the video</button>` : ""}</div>
    <h2>Find details online</h2>${lib.tmdb ? `<form id="find" class="row"><input name="q" value="${esc(s.title)}" aria-label="Name to look up" required style="max-width:340px"><button>Search TMDB</button></form><div id="hits" class="pick"></div>` : `<p class="dim">Add a free TMDB key in <a href="#/settings"><u>Settings</u></a> to look up posters and cast.</p>`}` : ""}`,
  ready() {
    $("form").onsubmit = act(async e => { const r = await api("/api/series", {...Object.fromEntries(new FormData(e.target)), id: s.id}); location.hash = "#/series/" + r.id; });
    if (s.id) {
      $("#pic").onchange = act(async e => {
        const f = e.target.files[0]; if (!f) return;
        const im = await createImageBitmap(f).catch(() => { throw new Error("That picture couldn't be read"); });
        const k = Math.min(1, 700 / im.width, 1050 / im.height), c = document.createElement("canvas");
        c.width = Math.round(im.width * k); c.height = Math.round(im.height * k); c.getContext("2d").drawImage(im, 0, 0, c.width, c.height);
        await api("/api/poster", {id: s.id, image: c.toDataURL("image/jpeg", .88).split(",")[1]}); location.hash = "#/series/" + s.id; });
      if ($("#frame")) $("#frame").onclick = act(async () => { await api("/api/poster/frame", {id: s.id}); location.hash = "#/series/" + s.id; });
      if ($("#find")) $("#find").onsubmit = act(async e => {
        const hits = await api("/api/tmdb/search", {q: e.target.q.value});
        $("#hits").innerHTML = hits.map(h => `<button data-t="${h.tmdb_id}">${esc(h.title)} ${h.year ? `(${h.year})` : ""}${h.indian ? "" : " <small>not Indian</small>"}<p>${esc(h.plot || "No description")}</p></button>`).join("") || `<p class="dim">TMDB has nothing by that name.</p>`;
        $("#hits").querySelectorAll("button").forEach(b => b.onclick = act(async () => { await api("/api/tmdb/apply", {id: s.id, tmdb_id: b.dataset.t}); location.hash = "#/series/" + s.id; })); });
    }
    let sure = false;
    if (s.id) $("#del").onclick = act(async e => {
      if (!sure) { sure = true; e.target.textContent = "Press again to remove. Files are kept."; return; }
      await api("/api/series/delete", {id: s.id}); location.hash = "#/catalogue"; });
  }};
}

function settings() {
  return {html: `<h1>Settings</h1><h2>Online details</h2><p>Hawas can get posters, cast and episode counts from TMDB. You need your own free key, from the API page in your TMDB account settings.</p>
    <form class="edit"><label>TMDB key<input name="key" type="password" autocomplete="off" placeholder="${lib.tmdb ? "Key saved. Type a new one to replace it" : ""}" required></label>
    <div class="row"><button class="main">Save key</button>${lib.tmdb ? `<button type="button" id="all">Look up all series</button><button type="button" id="rm">Remove key</button>` : ""}</div></form>
    <p id="fs" class="dim" style="margin-top:14px">${esc(lib.fill.message)}</p>
    <p class="dim">Only exact Indian matches are filled in by themselves, and details you typed are kept. For the rest, open a series, choose Edit details and pick the right one.</p>
    <small>This product uses the TMDB API but is not endorsed or certified by TMDB.</small>`,
  ready() {
    const me = turn, tick = () => { poll = setTimeout(async () => { const l = await api("/api/library").catch(() => null); if (me !== turn) return;
      if (l) { $("#fs").textContent = l.fill.message; if (!l.fill.running) return; } tick(); }, 1200); };
    $("form").onsubmit = act(async e => { await api("/api/tmdb/key", {key: e.target.key.value.trim()}); toast("Key saved"); go(); });
    if (lib.tmdb) { $("#all").onclick = act(async () => { await api("/api/tmdb/all", {}); $("#fs").textContent = "Looking up details"; tick(); });
      $("#rm").onclick = act(async () => { await api("/api/tmdb/key", {key: ""}); go(); }); }
    if (lib.fill.running) tick();
  }};
}

async function review() {
  const all = await api("/api/review"), list = all.filter(f => f.state === "review"), ign = all.filter(f => f.state === "ignored");
  const item = f => { const g = lib.series.find(s => s.id === f.suggest_id);
    return `<form class="item" data-id="${f.id}"><div class="file">${esc(f.path)}</div><b>${esc(f.reason)}</b>
    <div class="fields"><label>Series<input name="title" list="sl" required value="${esc(g ? g.title : f.title)}"></label>
    ${["season", "part", "episode"].map(k => `<label>${k[0].toUpperCase() + k.slice(1)}<input name="${k}" inputmode="numeric" value="${esc(f[k])}" ${k === "episode" ? "required" : ""}></label>`).join("")}</div>
    ${f.title ? `<label class="check"><input type="checkbox" name="remember" checked>Do the same for every file named "${esc(f.title)}"</label>` : ""}
    <div class="row"><button class="main">Confirm</button><button type="button" data-ign="${f.id}">Ignore file</button></div></form>`; };
  return {html: `<h1>Review</h1><p class="dim">Hawas wasn't sure about these files. Check the series and episode, then confirm.</p>
    <datalist id="sl">${lib.series.map(s => `<option value="${esc(s.title)}">`).join("")}</datalist>
    ${list.map(item).join("") || `<div class="note">Nothing to review.</div>`}
    ${ign.length ? `<h2>Ignored files</h2>${ign.map(f => `<div class="ep"><div class="file" style="flex:1">${esc(f.path)}</div><button data-un="${f.id}">Bring back</button></div>`).join("")}` : ""}`,
  ready() {
    main.querySelectorAll("form.item").forEach(f => f.onsubmit = act(async () => {
      const d = Object.fromEntries(new FormData(f)); await api("/api/assign", {...d, id: f.dataset.id, remember: !!d.remember}); toast("Sorted"); go(); }));
    const st = (sel, k, state) => main.querySelectorAll(sel).forEach(b => b.onclick = act(async () => { await api("/api/file-state", {id: b.dataset[k], state}); go(); }));
    st("[data-ign]", "ign", "ignored"); st("[data-un]", "un", "review");
  }};
}

async function play(arg) {
  const [sid, fid] = arg.split("-").map(Number), s = await api("/api/series/" + sid);
  const i = s.episodes.findIndex(e => e.id === fid), e = s.episodes[i], nx = s.episodes[i + 1];
  if (!e) throw new Error("That episode is no longer in this series");
  return {html: `<video controls autoplay playsinline></video>
    <div id="seek" class="row" hidden><input type="range" min="0" max="${Math.floor(e.duration)}" step="1" aria-label="Position" style="flex:1;min-width:180px"><small id="at"></small></div>
    <div class="row head" style="margin-top:16px"><div><h1>${esc(s.title)}</h1><small>${code(e)}</small></div>
    <div class="row"><a class="btn" href="#/series/${sid}">All episodes</a>${nx ? `<a class="btn main" href="#/play/${sid}-${nx.id}">Next episode</a>` : ""}</div></div>
    <p id="msg" class="dim"></p><button id="conv">No picture or sound? Convert while playing</button>`,
  ready() {
    const v = $("video"), r = $("#seek input"); let off = 0, conv = false, saved = 0, first = true;
    const now = () => off + v.currentTime, total = () => e.duration || (conv ? 0 : v.duration) || 0;
    const convertAt = t => { conv = true; off = Math.max(0, t); v.src = `/convert/${e.id}?t=${off}`; v.play().catch(() => {}); $("#seek").hidden = !e.duration; $("#conv").hidden = true;
      $("#msg").textContent = "Converting on your server. Use the slider under the video to jump."; };
    const save = done => api("/api/progress", {id: e.id, pos: now(), dur: total(), done}).catch(() => {});
    v.src = "/video/" + e.id;
    v.onloadedmetadata = () => { if (!conv && first && e.pos > 5) v.currentTime = e.pos; first = false; };
    v.onerror = () => { if (!conv) convertAt(now() || e.pos); else $("#msg").textContent = "This file couldn't be played. It may be damaged."; };
    v.ontimeupdate = () => { if (conv && document.activeElement !== r) r.value = now(); $("#at").textContent = `${clock(now())} / ${clock(total())}`;
      if (!v.seeking && Math.abs(now() - saved) > 10) { saved = now(); save(); } };
    v.onended = async () => {
      if (conv && e.duration && now() < e.duration * .9) { $("#msg").textContent = "Converting stopped early. Move the slider to carry on."; return; }
      await save(true); v.dataset.done = 1; if (location.hash !== "#/play/" + arg) return; location.hash = nx ? `#/play/${sid}-${nx.id}` : `#/series/${sid}`; };
    r.onchange = () => { convertAt(Number(r.value)); r.blur(); };
    $("#conv").onclick = () => convertAt(now());
    leave = () => { if (!v.dataset.done && now() > 5) save(); v.onerror = v.onended = null; v.removeAttribute("src"); v.load(); };
  }};
}
window.addEventListener("hashchange", go);
gate();
