import { KINDS, el, icon, btn, api, toast, fail, money, day, clone, download, dialog, confirm, number, diff } from "./lib.js";
import { paper, refresh, highlight, at } from "./paper.js";

const app = document.getElementById("app");
let S = null;                     // what /api/start sent
let leave = null;                 // called before the page changes

/* ================================================================== frame */
const PAGES = [["", "Home"], ["register", "Register"], ["powers", "Financial powers"], ["settings", "Settings"]];
function themeButton() {
  const order = ["auto", "light", "dark"], names = { auto: ["auto", "Theme: same as device"], light: ["sun", "Theme: light"], dark: ["moon", "Theme: dark"] };
  const b = btn("", "auto", () => { const t = order[(order.indexOf(now()) + 1) % 3]; window.setTheme(t); draw(); toast(names[t][1]); }, "quiet icon");
  const now = () => localStorage.getItem("theme") || "auto";
  const draw = () => { b.replaceChildren(icon(names[now()][0])); b.title = names[now()][1]; b.setAttribute("aria-label", names[now()][1]); };
  draw(); return b;
}
function frame(on, ...content) {
  document.title = (PAGES.find((p) => p[0] === on)?.[1] || "") + " | HESCO Document Maker";
  app.replaceChildren(el("nav.top", el("img", { src: "logo.png", alt: "HESCO" }),
    PAGES.map(([k, t]) => el("a.nav" + (k === on ? ".on" : ""), { href: "#/" + k, "aria-current": k === on ? "page" : null }, t)), el("span.grow"), themeButton()),
  el("main.wrap", content));
}
async function route() {
  if (leave) { const l = leave; leave = null; await l(); }
  document.querySelectorAll("dialog").forEach((d) => d.close());
  const [page, a, b] = location.hash.replace(/^#\/?/, "").split("?")[0].split("/");
  try {
    S ||= await api("start");
    if (page === "doc") await openEditor(api(`docs/${a}${b ? "?version=" + b : ""}`), { version: b });
    else if (page === "copy") await openEditor(api(`docs/${a}?copy=true`), { dirty: true });
    else if (page === "draft") await openEditor(api("drafts/" + a), { draft: a, dirty: true });
    else if (page === "new" && pending) { const p = pending; pending = null; await openEditor(p.doc, p); }
    else await ({ register, powers, settings }[page] || home)();
  } catch (e) {
    if (e.message === "Please sign in.") return;
    fail(e); if (page) location.hash = "#/"; else app.replaceChildren(el("div.login", el("p", e.message), btn("Try again", null, route, "main")));
  }
}
let pending = null;
function openNew(doc, opt = {}) { pending = { doc, dirty: true, ...opt }; location.hash = "#/new/" + Date.now(); }

window.addEventListener("hashchange", route);
window.addEventListener("signin", () => {
  if (document.querySelector(".login")) return;
  const pw = el("input.in", { type: "password", autocomplete: "current-password", id: "pw" }), msg = el("p.small", { style: "color:var(--bad)" });
  const form = el("form.login.card", { onsubmit: async (e) => {
    e.preventDefault();
    try { await api("login", { password: pw.value }); S = null; if (over) over.remove(); else route(); } catch (x) { msg.textContent = x.message; pw.select(); }
  } }, el("img", { src: "logo.png", alt: "HESCO", style: "height:52px;background:#fff;border-radius:6px" }), el("h1", "Document Maker"), el("label.f", el("span", "Password"), pw), msg, el("button.btn.main", { style: "width:100%" }, "Sign in"));
  // an open document must survive an expired sign-in
  const over = document.querySelector(".ed") ? el("div", { style: "position:fixed;inset:0;z-index:99;background:var(--bg)" }, form) : null;
  if (over) document.body.append(over); else app.replaceChildren(form);
  pw.focus();
});

/* ================================================================== home */
const compose = { kind: "noting", text: "", files: [] };
const HINT = {
  noting: "Example: Motor of Tubewell No. 5 Hussainabad burnt, residents complained, inspected. Winding 45 kg at 1250, bearings 2 nos. at 1800, labour 6500.",
  labour: "Example: Allah Dino s/o Muhammad Bux, 3 labourers for 4 days at 1500, excavation for sewer line, Hussainabad Colony.",
  voucher: "Example: Approval for tubewell motor: Al-Madina Electric CM 112 dated 12.12.26 Rs. 56,250, and Star Bearings CM 40, Rs. 3,600.",
};
async function shrink(file) {              // phone photos are 5-10 MB: smaller ones read just as well
  if (!/^image\/(jpeg|png|webp)$/.test(file.type) || file.size < 1.5e6) return file;
  try {
    const bmp = await createImageBitmap(file), k = Math.min(1, 2600 / Math.max(bmp.width, bmp.height));
    const c = el("canvas"); c.width = bmp.width * k; c.height = bmp.height * k;
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.88));
    return blob && blob.size < file.size ? new File([blob], file.name.replace(/\.\w+$/, ".jpg"), { type: "image/jpeg" }) : file;
  } catch { return file; }
}
async function home() {
  const ai = S.config.writer, tiles = el("div.tiles", { role: "group", "aria-label": "Type of document" });
  const text = el("textarea", { "aria-label": "Describe the case", oninput: () => { compose.text = text.value; ready(); }, value: compose.text });
  const pics = el("div.photos"), say = el("span.small.dim.grow", { "aria-live": "polite" });
  const pick = el("input", { type: "file", multiple: true, accept: "image/*,.pdf,.docx,.doc", hidden: true, onchange: () => { add(pick.files); pick.value = ""; } });
  const go = btn("Write it for me", null, write, "main"), blank = btn("Start with a blank form", null, startBlank, "quiet");
  const box = el("div.card.composer", { ondragover: (e) => { e.preventDefault(); box.classList.add("drop"); }, ondragleave: () => box.classList.remove("drop"),
    ondrop: (e) => { e.preventDefault(); box.classList.remove("drop"); add(e.dataTransfer.files); } },
    text, pics, el("div.line", btn("Add photo or file", "photo", () => pick.click()), pick, say, blank, go));
  text.addEventListener("paste", (e) => { if (e.clipboardData.files.length) { e.preventDefault(); add(e.clipboardData.files); } });
  function add(fs) { compose.files.push(...fs); draw(); }
  function ready() { go.disabled = !ai || !(compose.text.trim() || compose.files.length); }
  function draw() {
    tiles.replaceChildren(...Object.entries(KINDS).map(([k, [t, d]]) => el("button.tile", { type: "button", "aria-pressed": String(k === compose.kind), onclick: () => { compose.kind = k; draw(); } }, el("b", t), el("span", d))));
    text.placeholder = HINT[compose.kind] + "\nEnglish, Urdu or Roman Urdu.";
    pics.replaceChildren(...compose.files.map((f, i) => el("figure", /^image\/(?!hei)/.test(f.type) ? el("img", { src: URL.createObjectURL(f), alt: f.name }) : el("div.file", f.name),
      el("button", { type: "button", "aria-label": "Remove " + f.name, onclick: () => { compose.files.splice(i, 1); draw(); } }, "×"))));
    ready();
  }
  async function write() {
    const kind = compose.kind, files = [...compose.files], form = new FormData();
    go.disabled = blank.disabled = true; const steps = files.length ? ["Reading the pages…", "Writing the document…", "Checking the wording…"] : ["Writing the document…", "Checking the wording…"];
    let n = 0; const show = () => say.replaceChildren(el("span.line", el("span.spin"), steps[Math.min(n++, steps.length - 1)])); show(); const t = setInterval(show, 12000);
    try {
      form.append("kind", kind); form.append("notes", compose.text);
      for (const f of files) form.append("files", await shrink(f));
      const doc = await api("draft", form);
      compose.text = ""; compose.files = [];
      if (box.isConnected) openNew(doc, { photos: files }); else await keep(kind, doc);
    } catch (e) { fail(e); } finally { clearInterval(t); say.textContent = ""; blank.disabled = false; ready(); }
  }
  async function keep(kind, doc) { await api("drafts/" + key(), { kind, data: doc.data }, { method: "PUT" }); toast("Your document is ready. Find it on Home under “Not finished”."); }
  function startBlank() {
    if (compose.kind !== "noting") return api("new", { kind: compose.kind }).then(openNew).catch(fail);
    const d = dialog("What is the noting about?", el("div.chips", S.starters.map((s) => el("button.chip", { type: "button", onclick: () => { d.close(); api("new", { kind: "noting", starter: s }).then(openNew).catch(fail); } }, s))));
  }
  draw();
  const list = el("div"), drafts = el("div"), q = { q: "", kind: "", month: "" };
  frame("", el("h1", "What do you want to write?"), el("p.dim", "Describe the case in your own words, add a photo of the draft, or both."), tiles,
    ai ? null : el("div.note.warn", "To have documents written for you, add an AI key in ", el("a", { href: "#/settings" }, "Settings"), ". Everything else works without it."),
    box, drafts, el("h2", { style: "margin-top:2rem" }, "Your documents"), list);
  let timer;
  const months = el("select.in", { "aria-label": "Month", onchange: (e) => { q.month = e.target.value; load(); } });
  const results = el("div");
  list.append(el("div.filters", el("input.in", { type: "search", placeholder: "Search by name, place, firm or amount", "aria-label": "Search", oninput: (e) => { clearTimeout(timer); timer = setTimeout(() => { q.q = e.target.value; load(); }, 250); } }),
    el("select.in", { "aria-label": "Type", onchange: (e) => { q.kind = e.target.value; load(); } }, el("option", { value: "" }, "All types"), Object.entries(KINDS).map(([k, [t]]) => el("option", { value: k }, t))), months), results);
  let first = true, limit = 20;
  async function load() {
    const r = await api("docs?" + new URLSearchParams(q)).catch((e) => { fail(e); });
    if (!r) return;
    if (first) { months.append(el("option", { value: "" }, "All months"), ...r.months.map((m) => el("option", { value: m }, new Date(m + "-15").toLocaleString("en", { month: "long", year: "numeric" })))); first = false; }
    drafts.replaceChildren(...(r.drafts.length ? [el("h2", { style: "margin-top:1.6rem" }, "Not finished"), el("div.card.list", r.drafts.map((d) => el("div.row",
      el("button.open", { onclick: () => { location.hash = "#/draft/" + d.key; } }, el("div.t", d.title), el("div.small.dim", `${KINDS[d.kind][0]}, ${money(d.amount)}, ${day(d.at, 1)}`)), btn("Continue", null, () => { location.hash = "#/draft/" + d.key; }, "sm"),
      btn("", "bin", () => confirm("Discard this draft?", "It was never saved, so it can’t be brought back.", "Discard", () => api("drafts/" + d.key, undefined, { method: "DELETE" }).then(load).catch(fail)), "quiet icon sm", { "aria-label": "Discard draft" }))))] : []));
    results.replaceChildren(r.docs.length ? el("div.card.list", r.docs.slice(0, limit).map((d) => docRow(d, load))) : el("div.card.dim", r.total ? "Nothing matches your search." : "Documents you save appear here."),
      el("div.line", { style: "margin-top:.8rem" }, r.docs.length > limit && btn(`Show more (${r.docs.length - limit})`, null, () => { limit += 40; load(); }),
        r.docs.length > 1 && btn("Download these as ZIP", "load", () => download("/api/zip?ids=" + r.docs.map((d) => d.id).join(",")), "quiet"),
        r.deleted.length > 0 && btn(`Deleted (${r.deleted.length})`, "bin", () => bin(r.deleted, load), "quiet"), btn("Open a data file", "clip", () => openFile.click(), "quiet")));
  }
  const openFile = el("input", { type: "file", accept: ".json", hidden: true, onchange: () => { const f = new FormData(); f.append("file", openFile.files[0]); openFile.value = ""; api("open-file", f).then((d) => openNew(d)).catch(fail); } });
  list.append(openFile);
  load();
}
const files = (d) => [btn("PDF", "load", () => download(`/api/docs/${d.id}/file/pdf`), "sm"), btn("Word", "load", () => download(`/api/docs/${d.id}/file/docx`), "sm")];
function docRow(d, reload) {
  return el("div.row", el("button.open", { onclick: () => { location.hash = "#/doc/" + d.id; } }, el("div.t", d.title), el("div.small.dim.num", `${KINDS[d.kind][0]}, ${money(d.amount)}, ${day(d.updated)} `, d.status && el("span.tag." + (d.status === "Approved" ? "good" : "warn"), d.status))),
    btn("Edit", "pen", () => { location.hash = "#/doc/" + d.id; }, "sm"), files(d),
    btn("", "copy", () => { location.hash = "#/copy/" + d.id; }, "quiet icon sm", { title: "Make a copy", "aria-label": "Make a copy" }),
    btn("", "bin", () => confirm("Delete this document?", `“${d.title}” moves to Deleted. You can restore it from there.`, "Delete", () => api(`docs/${d.id}/delete`, {}).then(() => { toast("Deleted"); reload(); }).catch(fail)), "quiet icon sm", { title: "Delete", "aria-label": "Delete" }));
}
function bin(docs, reload) {
  const d = dialog("Deleted documents", el("div.card.list", docs.map((x) => el("div.row", el("div.grow", el("div.t", x.title), el("div.small.dim", `${KINDS[x.kind][0]}, ${money(x.amount)}`)), btn("Restore", "undo", () => api("restore", { key: x.key }).then(() => { d.close(); toast("Restored"); reload(); }).catch(fail), "sm")))));
}
const key = () => "d" + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

/* ================================================================== editor */
async function openEditor(promise, opt) {
  const got = await promise, kind = got.kind, noting = kind === "noting";
  let data = got.data, info = got.info, doc = got.doc, dirty = !!opt.dirty, pages = 0, draftKey = opt.draft || key();
  let undo = [], redo = [], stable = clone(data), mark = null, focus = "", tab = "assistant", alive = true;
  const history = [], chatLog = el("div.log"), desk = el("div.desk"), side = el("aside.side"), root = el("div.ed");
  const bUndo = btn("", "undo", () => step(undo, redo), "quiet icon", { title: "Undo (Ctrl+Z)", "aria-label": "Undo" }), bRedo = btn("", "redo", () => step(redo, undo), "quiet icon", { title: "Redo (Ctrl+Y)", "aria-label": "Redo" });
  const bSave = btn("Save", "save", save, "main"), title = el("div.title.grow"), pageTag = el("button.chip", { type: "button", onclick: preview, title: "See the printed pages" });
  let page, tComp, tPages, tDraft, tSnap, seq = 0;

  /* ---- changes */
  const ctx = { get data() { return data; }, get info() { return info; }, units: S.units, workers: S.workers, touch, redraw, ask: askAbout, details: () => show("details") };
  function touch(structural) {
    dirty = true; draw();
    if (structural) snap(); else { clearTimeout(tSnap); tSnap = setTimeout(snap, 700); }
    clearTimeout(tComp); tComp = setTimeout(compute, 250);
    clearTimeout(tPages); tPages = setTimeout(countPages, 1600);
    clearTimeout(tDraft); tDraft = setTimeout(autosave, 1500);
  }
  function snap() {
    clearTimeout(tSnap);
    if (JSON.stringify(stable) === JSON.stringify(data)) return;
    undo.push(stable); if (undo.length > 150) undo.shift(); redo = []; stable = clone(data); draw();
  }
  function step(from, to) {
    if (from === undo) snap();
    if (!from.length) return;
    to.push(stable); replace(from.pop(), null, true);
  }
  function replace(next, before, keepUndo) {          // a new version of the whole document
    if (!keepUndo) snap();
    data = clone(next); mark = before; if (!keepUndo) snap(); else stable = clone(data);
    touch(); clearTimeout(tSnap); clearTimeout(tComp); redraw(); compute(true);
  }
  async function compute(full) {
    const n = ++seq;
    try { const r = await api("compute", { kind, data, doc_id: doc?.id || "" }); if (n !== seq || !alive) return; info = r; } catch (e) { return fail(e); }
    refresh(page, data, info); if (full === true && noting) redraw(null, false, true); draw();
    if (tab === "check") paneCheck(); if (tab === "details") detailsInfo();
  }
  async function countPages() {
    if (!S.config.pdf) return;
    const now = JSON.stringify(data);
    try { const r = await api("pages", { kind, data }); if (alive && now === JSON.stringify(data)) { pages = r.count; draw(); } } catch { /* shown when saving */ }
  }
  async function autosave() { if (dirty && alive) await api("drafts/" + draftKey, { kind, data, doc_id: doc?.id || "" }, { method: "PUT" }).catch(() => {}); }

  /* ---- drawing */
  function redraw(path, end, keepScroll) {
    const y = desk.scrollTop, active = path || (keepScroll && document.activeElement?.dataset?.p);
    page = paper(kind, ctx); desk.replaceChildren(page); refresh(page, data, info);
    const first = highlight(page, mark, data);
    if (focus) page.querySelector(`[data-blk="${focus}"]`)?.classList.add("sel");
    desk.scrollTop = y;
    const e = active && page.querySelector(`[data-p="${active}"]`);
    if (e) { e.focus({ preventScroll: !!keepScroll }); const s = getSelection(); s.selectAllChildren(e); if (end || !path) s.collapseToEnd(); else if (e.dataset.p.startsWith("paragraphs")) s.collapseToStart(); }
    else if (first && !keepScroll) first.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  function draw() {
    bUndo.disabled = !undo.length && JSON.stringify(stable) === JSON.stringify(data); bRedo.disabled = !redo.length;
    bSave.lastChild.textContent = dirty || !doc ? "Save" : "Saved"; bSave.disabled = !dirty && !!doc;
    title.textContent = (noting ? data.subject : kind === "labour" ? data.receiver_name : data.purpose || data.groups[0]?.description) || KINDS[kind][0];
    pageTag.hidden = !S.config.pdf; pageTag.replaceChildren(icon("eye"), !pages ? "Preview" : pages === 1 ? "1 page" : `${pages} pages`);
    const n = info.checks.length + info.powers.filter((p) => /warn|bad/.test(p.level)).length, b = side.querySelector(".n");
    if (b) { b.hidden = !n; b.textContent = n; }
    if (bFit) bFit.hidden = pages < 2;
  }

  /* ---- side panel */
  const TABS = [["assistant", "Assistant"], ["check", "Check"], ["details", "Details"], ...(opt.photos?.length ? [["photo", "Photo"]] : [])];
  const tabBar = el("div.tabs", { role: "tablist" }), pane = el("div.pane");
  function show(t) {
    tab = t; root.classList.add("open");
    tabBar.replaceChildren(...TABS.map(([k, l]) => el("button", { role: "tab", "aria-selected": String(k === t), onclick: () => show(k) }, l, k === "check" && el("span.n", { hidden: true }))), el("span.grow"), btn("", "x", () => root.classList.remove("open"), "quiet icon sm fab-x", { "aria-label": "Close panel" }));
    side.replaceChildren(tabBar, t === "assistant" ? chat : pane);
    if (t === "check") paneCheck(); if (t === "details") paneDetails(); if (t === "photo") panePhoto();
    draw();
  }

  /* ---- assistant */
  let running = null;
  const input = el("textarea", { rows: 2, "aria-label": "Tell the assistant what to change", onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } }, oninput: () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 190) + "px"; } });
  input.placeholder = noting ? "Add a point before the table about …" : "Change the rate to 1600 and the days to 5";
  const about = el("div"), quick = el("div.chips"), bSend = btn("", "send", () => (running ? running.abort() : send()), "main icon send", { "aria-label": "Send" });
  let bFit = null;
  if (noting) {
    bFit = el("button.chip", { type: "button", hidden: true, onclick: () => job("Make it fit on one page", "Shortening and counting the pages…", (s) => api("fit", { data }, { signal: s })) }, "Fit on one page");
    const q = (label, instruction) => el("button.chip", { type: "button", onclick: () => ask(instruction, label) }, label);
    quick.append(el("button.chip", { type: "button", onclick: improve }, "Improve everything"), bFit,
      q("Make it audit-proof", "Strengthen this noting so that it stands up in audit: necessity, basis of quantities and rates, and competency must be clear. Do not invent facts; list in your reply what I should confirm or attach."),
      q("Share responsibility", "Narrate the noting so that the SDO and the XEN are accountable for scrutiny and approval too if it is ever brought up in audit. Put the true process on record; do not claim an inspection or direction I have not told you about."),
      q("More formal", "Make the wording more formal and professional without changing any fact."), q("Shorter", "Make the paragraphs clearly shorter. Keep every fact that the approval needs."));
  }
  const chat = el("div.chat", chatLog, el("div.ask", about, quick, el("div.box", input, bSend)));
  const bubble = (who, ...c) => { const m = el("div.msg." + who, c); chatLog.append(m); chatLog.scrollTop = 1e6; return m; };
  function askAbout(path) { focus = path; show("assistant"); drawAbout(); page.querySelectorAll(".sel").forEach((e) => e.classList.remove("sel")); page.querySelector(`[data-blk="${path}"]`)?.classList.add("sel"); input.focus(); }
  function drawAbout() {
    const point = focus.startsWith("paragraphs") && +focus.split(".")[1] + 1 + (focus.startsWith("paragraphs_after") ? data.paragraphs_before.length : 0);
    about.replaceChildren(...(focus ? [el("button.chip.about", { type: "button", title: "Ask about the whole document instead", onclick: () => { focus = ""; page.querySelectorAll(".sel").forEach((e) => e.classList.remove("sel")); drawAbout(); } }, "About " + (point ? "point " + point : "the subject"), icon("x")),
      el("div.chips", { style: "margin-bottom:.45rem" }, [["Improve", "Improve the wording of this place only."], ["Shorten", "Shorten this place only."], ["Explain more", "Explain this place more fully, using only facts already in the document."]].map(([l, t]) => el("button.chip", { type: "button", onclick: () => ask(t, l + " " + (point ? "point " + point : "the subject")) }, l)))] : []));
    quick.hidden = !!focus;
  }
  const send = () => { const t = input.value.trim(); if (t && !running) { input.value = ""; input.style.height = "auto"; ask(t); } };
  function ask(instruction, label) {
    const f = focus && at(data, focus) !== undefined ? focus : "";
    return job(label || instruction, "Working on it…", (s) => api("assist", { kind, data, instruction, history: history.slice(-8), focus: f, pages }, { signal: s }), instruction);
  }
  async function job(label, wait, call, said = label) {
    if (running) return toast("One moment, the last request is still running.");
    if (!S.config.writer && !/one page/.test(label)) return noKey();
    show("assistant"); bubble("user", label); const w = bubble("wait", el("span.spin"), wait); running = new AbortController(); bSend.replaceChildren(icon("x"));
    const before = JSON.stringify(data);
    try {
      const r = await call(running.signal);
      if (!alive) return;
      history.push({ who: "user", text: said }); if (r.reply) history.push({ who: "assistant", text: r.reply });
      if (r.findings) return findings(r);
      bubble("ai", r.reply);
      if (JSON.stringify(data) !== before) return bubble("err", "You changed the document in the meantime, so I did not touch it. Please ask again.");
      r.warnings.forEach((x) => chatLog.append(el("div.note.warn", x)));
      if (JSON.stringify(r.data) !== before) { const old = clone(data); replace(r.data, old); changes(r, old); countPages(); }
    } catch (e) { if (alive) bubble(e.name === "AbortError" ? "wait" : "err", e.name === "AbortError" ? "Stopped." : e.message); } finally {
      w.remove(); running = null; bSend.replaceChildren(icon("send")); focus = ""; drawAbout(); page.querySelectorAll(".sel").forEach((e) => e.classList.remove("sel")); chatLog.scrollTop = 1e6;
    }
  }
  function noKey() { show("assistant"); bubble("err", "The assistant needs an AI key. Add one on the Settings page."); };

  // The changes are already on the page; unticking one takes it back.
  function changes(r, old) {
    const base = r.base || old, on = r.edits.map(() => true); let applied = JSON.stringify(data);
    const box = el("div.chg-list");
    const live = () => JSON.stringify(data) === applied || (toast("The document has changed since. Use Undo instead."), false);
    const back = btn("Undo all", "undo", () => { if (live()) { replace(old, null); applied = JSON.stringify(data); box.remove(); bubble("wait", "Taken back."); } }, "sm");
    box.append(el("header", el("b.grow.small", r.edits.length ? `${r.edits.length} change${r.edits.length > 1 ? "s" : ""}, marked on the page` : "Changed on the page"), back),
      ...r.edits.map((e, i) => {
        const c = el("input", { type: "checkbox", checked: true, onchange: async () => {
          if (!live()) { c.checked = !c.checked; return; }
          on[i] = c.checked; row.classList.toggle("off", !c.checked);
          try { const x = await api("apply", { kind, data: base, edits: r.edits.filter((_, k) => on[k]) }); if (live()) { replace(x.data, old); applied = JSON.stringify(data); } } catch (x) { fail(x); }
        } });
        const row = editRow(e, c); return row;
      }));
    chatLog.append(box); chatLog.scrollTop = 1e6;
  }
  const editRow = (e, c) => el("div.chg", el("label.tick", c, el("span", el("b", e.place), e.why && el("span.dim.small", " " + e.why))), el("div.txt", diff(e.before, e.after)));

  /* ---- review: tick what should be done */
  function improve() { job("Improve everything", "Reading it as the approving officer and as an auditor…", (s) => api("review", { kind, data, pages }, { signal: s })); };
  function findings(r) {
    bubble("ai", r.verdict);
    if (!r.findings.length) return;
    const base = clone(data), can = r.findings.filter((f) => f.edits.length), on = new Set(can.filter((f) => f.importance !== "could"));
    const go = btn("", null, async () => {
      if (JSON.stringify(data) !== JSON.stringify(base)) return toast("The document has changed since. Run the check again.");
      const edits = [...on].flatMap((f) => f.edits.map((e) => ({ ...e, why: f.title })));
      try { const x = await api("apply", { kind, data: base, edits }); box.remove(); replace(x.data, base); changes({ edits, base, data: x.data }, base); countPages(); } catch (e) { fail(e); }
    }, "main sm");
    const count = () => { go.replaceChildren(`Apply ${on.size} ticked`); go.disabled = !on.size; };
    const box = el("div.chg-list", r.findings.map((f) => {
      const c = f.edits.length ? el("input", { type: "checkbox", checked: on.has(f), onchange: () => { c.checked ? on.add(f) : on.delete(f); count(); } }) : el("span", { style: "width:18px" }, "•");
      return el("div.chg", el("label.tick", c, el("span", el("b", f.title), " ", f.importance === "must" && el("span.tag.warn", "Important"), el("div.small.dim", f.why))),
        f.edits.length ? el("details.small", el("summary", "See the change"), f.edits.map((e) => el("div.txt", el("b.dim", e.place + ": "), diff(e.before, e.after)))) : el("div.small.dim", "Only you can settle this one."));
    }), can.length > 0 && el("footer", go));
    count(); chatLog.append(box); chatLog.scrollTop = 1e6;
  }

  /* ---- check, details, photo */
  function paneCheck() {
    pane.replaceChildren(el("p.dim.small", "Checked by the program as you type."),
      ...info.powers.map((p) => el("div.note" + (p.level === "note" || p.level === "info" ? "" : "." + p.level), p.text)), ...info.checks.map((c) => el("div.note.warn", c)),
      ...(!info.checks.length && !info.powers.length ? [el("div.note.good", "Nothing is missing.")] : []),
      el("h2", { style: "margin-top:1.2rem" }, "Ask the assistant to check"), el("p.dim.small", "It reads the document the way an officer or an auditor would, and lists what to improve. You tick what you want."), btn("Check and suggest", "chat", improve, "main"));
  }
  const inp = (label, path, more = {}) => el("label.f", el("span", label), el("input.in", { value: at(data, path) || "", ...more, onchange: (e) => { data[path] = e.target.value; touch(true); redraw(); } }));
  let infoBox;
  function detailsInfo() { if (infoBox) infoBox.replaceChildren(...info.powers.map((p) => el("div.note" + (/note|info/.test(p.level) ? "" : "." + p.level), p.text))); }
  function paneDetails() {
    infoBox = el("div");
    if (noting) {
      const own = data.signatories.length > 0;
      pane.replaceChildren(el("h2", "Clause"), el("div.chips", { style: "margin-bottom:.6rem" }, data.clauses.map((c) => el("button.chip", { type: "button", title: "Remove", onclick: () => { data.clauses = data.clauses.filter((x) => x !== c); touch(true); redraw(); paneDetails(); } }, c, icon("x")))),
        el("label.f", el("span", "Add a clause"), el("select.in", { onchange: (e) => { data.clauses.push(e.target.value); touch(true); redraw(); paneDetails(); } }, el("option", { value: "" }, "Choose…"), S.clauses.filter((c) => !data.clauses.includes(c.clause)).map((c) => el("option", { value: c.clause }, `${c.clause}  ${c.nature.slice(0, 90)}`)))),
        el("label.f", el("span", "Approving authority"), el("select.in", { onchange: (e) => { data.authority = e.target.value; touch(true); } }, el("option", { value: "" }, `Automatic${info.auto ? ": " + info.auto : ""}`), S.authorities.map((a) => el("option", { value: a.id, selected: a.id === data.authority }, a.title)))), infoBox,
        el("h2", { style: "margin-top:1rem" }, "Signatures"), el("label.tick", el("input", { type: "checkbox", checked: own, onchange: (e) => { data.signatories = e.target.checked ? [...info.chain] : []; touch(true); redraw(); paneDetails(); } }), el("span", "Choose the signing officers myself")),
        ...[own && el("label.f", el("span", "One officer on each line"), el("textarea.in", { value: data.signatories.join("\n"), onchange: (e) => { data.signatories = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean); touch(true); } }))].filter(Boolean),
        el("h2", { style: "margin-top:1rem" }, "Space"), el("label.tick", el("input", { type: "checkbox", checked: data.compact, onchange: (e) => { data.compact = e.target.checked; touch(true); } }), el("span", "Tighter table rows and bottom margin")),
        el("h2", { style: "margin-top:1rem" }, "Wording"), btn("Write the whole noting again", "chat", () => job("Write the whole noting again", "Writing…", (s) => api("rewrite", { data }, { signal: s }))));
      detailsInfo();
    } else if (kind === "labour") {
      pane.replaceChildren(el("label.f", el("span", "Work table"), el("select.in", { onchange: (e) => { data.table = e.target.value; touch(true); redraw(); } }, [["auto", "Automatic"], ["yes", "Always print it"], ["no", "Never print it"]].map(([v, l]) => el("option", { value: v, selected: v === data.table }, l)))), el("p.dim.small", "Automatic prints the table when there is a rate for days or several rows."),
        inp("Father’s name", "father_name"), inp("CNIC No.", "cnic", { inputmode: "numeric", placeholder: "00000-0000000-0" }), el("h2", { style: "margin-top:1rem" }, "Paid before"), el("div.chips", { id: "people" }));
      api("people").then((r) => pane.querySelector("#people")?.append(...(r.people.length ? r.people.map((p) => el("button.chip", { type: "button", onclick: () => { Object.assign(data, p); touch(true); redraw(); paneDetails(); } }, p.receiver_name)) : [el("span.dim.small", "Labourers from saved receipts appear here.")]))).catch(() => {});
    } else {
      const box = el("div"), rec = el("div");
      pane.replaceChildren(el("label.tick", el("input", { type: "checkbox", checked: data.subtotals, onchange: (e) => { data.subtotals = e.target.checked; touch(true); } }), el("span", "Print a sub-total for approvals with several vendors")), el("h2", { style: "margin-top:1rem" }, "Add an approved noting"), box, el("h2", { style: "margin-top:1rem" }, "Add a labour receipt"), rec);
      const row = (a, b, fn) => el("div.row", { style: "padding:.5rem 0" }, el("div.grow.small", el("div.t", a), el("span.dim", b)), btn("Add", "plus", fn, "sm"));
      const group = (g) => { if (data.groups.length === 1 && !data.groups[0].description && !data.groups[0].entries.some((e) => e.firm || e.amount)) data.groups = []; data.groups.push(g); touch(true); redraw(); };
      api("register").then((r) => { const l = r.entries.filter((e) => e.approved); box.append(...(l.length ? l.map((e) => row(e.voucher_text, money(e.amount), () => group({ description: e.voucher_text, register_id: e.id, entries: [{ date: "", cm_no: "-", firm: "", amount: 0 }] }))) : [el("p.dim.small", "Notings marked as approved in the register appear here.")])); }).catch(() => {});
      api("people").then((r) => rec.append(...(r.receipts.length ? r.receipts.slice(0, 12).map((x) => row(x.name, `${money(x.amount)}, ${x.date}`, () => { const e = { date: x.date, cm_no: "-", firm: x.name + " (labour)", amount: x.amount }, g = data.groups[data.groups.length - 1]; if (g?.description) { if (g.entries.length === 1 && !g.entries[0].firm && !g.entries[0].amount) g.entries = []; g.entries.push(e); touch(true); redraw(); } else group({ description: "Labour charges for " + x.work, entries: [e], register_id: "" }); })) : [el("p.dim.small", "Saved labour receipts appear here.")]))).catch(() => {});
    }
  }
  function panePhoto() { pane.replaceChildren(...opt.photos.map((f) => (/^image\/(?!hei)/.test(f.type) ? el("img", { src: URL.createObjectURL(f), alt: f.name, style: "width:100%;margin-bottom:1rem;border-radius:8px" }) : el("p", f.name)))); }

  /* ---- save, print */
  async function save() {
    snap(); bSave.disabled = true; bSave.firstChild.replaceWith(el("span.spin"));
    const sent = JSON.stringify(data);
    try {
      const r = await api("save", { kind, data, doc_id: doc?.id || "", draft: draftKey });
      doc = r.doc; info = r.info;
      if (JSON.stringify(data) === sent) { data = r.data; stable = clone(data); dirty = false; clearTimeout(tDraft); mark = null; redraw(null, false, true); }
      historyReplace("#/doc/" + doc.id); r.error ? toast("Saved, but the PDF could not be made: " + r.error, true) : toast("Saved"); return true;
    } catch (e) { fail(e); return false; } finally { bSave.firstChild.replaceWith(icon("save")); draw(); }
  }
  const historyReplace = (h) => window.history.replaceState(null, "", h);
  const get = async (what) => { if ((dirty || !doc) && !(await save())) return; download(`/api/docs/${doc.id}/file/${what}`); };
  async function preview() {
    const body = el("div.line", el("span.spin"), "Making the pages…"); dialog("Printed pages", body, { big: true, buttons: [btn("PDF", "load", () => get("pdf"), "main"), btn("Word", "load", () => get("docx"))] });
    try { const r = await api("pages", { kind, data, images: true }); pages = r.count; draw(); body.className = ""; body.replaceChildren(...r.images.map((s, i) => el("img", { src: s, alt: "Page " + (i + 1) }))); } catch (e) { body.textContent = e.message; }
  }
  const menu = el("div", { hidden: true, onclick: () => { menu.hidden = true; } }, btn("Make a copy", "copy", async () => { if ((dirty || !doc) && !(await save())) return; location.hash = "#/copy/" + doc.id; }, "quiet"), btn("Earlier versions", "undo", versions, "quiet"), btn("Print preview", "eye", preview, "quiet"),
    btn("Delete", "bin", () => confirm("Delete this document?", "It moves to Deleted on the Home page, where you can restore it.", "Delete", async () => { try { dirty = false; clearTimeout(tDraft); await api("drafts/" + draftKey, undefined, { method: "DELETE" }); if (doc) await api(`docs/${doc.id}/delete`, {}); location.hash = "#/"; } catch (e) { fail(e); } }), "quiet danger"));
  async function versions() {
    const l = doc ? await api(`docs/${doc.id}/versions`).catch(() => []) : [];
    const d = dialog("Earlier versions", l.length ? el("div", el("p.dim.small", "Opening one does not change anything until you save."), el("div.card.list", l.map((v) => el("div.row", el("span.grow", day(v.updated, 1)), el("span.num", money(v.amount)), btn("Open", null, () => { d.close(); api(`docs/${doc.id}?version=${v.key}`).then((r) => { replace(r.data, null); toast("Earlier version opened. Save to keep it, or Undo."); }).catch(fail); }, "sm"))))) : el("p.dim", "Each time you save changes, the version before is kept here."));
  }
  function keysDown(e) {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    const k = e.key.toLowerCase(), inBox = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName);
    if (k === "s") { e.preventDefault(); if (dirty || !doc) save(); } else if (!inBox && k === "z" && !e.shiftKey) { e.preventDefault(); step(undo, redo); } else if (!inBox && (k === "y" || (k === "z" && e.shiftKey))) { e.preventDefault(); step(redo, undo); }
  }
  const warn = (e) => { if (dirty) { autosave(); e.preventDefault(); } };
  document.addEventListener("keydown", keysDown); window.addEventListener("beforeunload", warn);
  const outside = (e) => { if (!e.target.closest(".menu")) menu.hidden = true; }; document.addEventListener("click", outside);
  leave = async () => { snap(); clearTimeout(tDraft); if (opt.dirty && !undo.length && !opt.photos && !got.warnings) dirty = opt.draft ? dirty : false; await autosave(); alive = false; running?.abort(); [tComp, tPages].forEach(clearTimeout); document.removeEventListener("keydown", keysDown); document.removeEventListener("click", outside); window.removeEventListener("beforeunload", warn); };

  root.append(el("header.top", btn("", "back", () => { location.hash = "#/"; }, "quiet icon", { "aria-label": "Back to home", title: "Back to home" }), title, pageTag, bUndo, bRedo, el("span.hide-s", themeButton()), bSave, btn("PDF", "load", () => get("pdf"), "hide-s"), btn("Word", "load", () => get("docx"), "hide-s"),
    el("div.menu", btn("", "more", () => { menu.hidden = !menu.hidden; }, "quiet icon", { "aria-label": "More" }), menu)), desk, side, btn("Assistant", "chat", () => show("assistant"), "main fab"));
  menu.append(btn("Download PDF", "load", () => get("pdf"), "quiet show-s"), btn("Download Word", "load", () => get("docx"), "quiet show-s"));
  app.replaceChildren(root); document.title = KINDS[kind][0] + " | HESCO Document Maker";
  redraw(); show("assistant"); if (innerWidth <= 1000) root.classList.remove("open");
  bubble("ai", opt.photos || got.warnings ? "Here is your document. Click any text on the page to change it, or tell me what to change." : "Click any text on the page to change it, or tell me what to change. I work in English, Urdu and Roman Urdu.");
  if (got.warnings?.length) chatLog.append(el("div.note.warn", el("b", "Please check or add"), got.warnings.map((w) => el("div", w))));
  if (dirty) tDraft = setTimeout(() => { if (opt.photos || got.warnings || opt.draft) autosave(); }, 800);
  countPages();
}

/* ================================================================== register */
async function register(fy = "") {
  const r = await api("register?fy=" + encodeURIComponent(fy)), again = () => register(r.fy).catch(fail);
  frame("register", el("div.line", el("div.grow", el("h1", "Register of notings"), el("p.dim", "Every noting you save is listed here. Mark it as approved to use it in a hand receipt and to count it against the yearly budget.")),
    el("label.f", el("span", "Fiscal year"), el("select.in", { onchange: (e) => register(e.target.value).catch(fail) }, r.years.map((y) => el("option", { value: y, selected: y === r.fy }, y))))),
  el("div.card.list", { style: "margin-bottom:1.4rem" }, r.entries.length ? r.entries.map((e) => {
    const on = el("input.in", { type: "date", value: e.on, style: "width:auto", hidden: !e.approved, "aria-label": "Approved on", onchange: () => set(true) });
    const set = (ok) => api("register/" + e.id, { approved: ok, on: ok ? on.value || new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10) : "" }).then(again).catch(fail);
    return el("div.row", el("button.open", { onclick: () => { if (e.doc) location.hash = "#/doc/" + e.doc; } }, el("div.t", e.subject), el("div.small.dim.num", `${money(e.amount)}, clause ${e.clause || "not chosen"}, ${e.authority || "no authority"}, ${day(e.created)}`)),
      el("label.tick", { style: "margin:0;align-items:center" }, el("input", { type: "checkbox", checked: e.approved, onchange: (x) => set(x.target.checked) }), "Approved"), on,
      btn("", "bin", () => confirm("Remove from the register?", "The document itself stays. Its amount no longer counts against the budget.", "Remove", () => api("register/" + e.id, undefined, { method: "DELETE" }).then(again).catch(fail)), "quiet icon sm", { "aria-label": "Remove from register", title: "Remove from register" }));
  }) : el("div.row.dim", "No notings in this year yet.")),
  r.clauses.length > 0 && el("div", el("h2", "By clause"), el("div.card.scroll", el("table.d", el("thead", el("tr", el("th", "Clause"), el("th", "Nature"), el("th.r", "Approved"), el("th.r", "Pending"), el("th.r", "Yearly budget"), el("th.r", "Left"))),
    el("tbody", r.clauses.map((c) => el("tr", el("td", c.clause), el("td", c.nature), el("td.r", money(c.approved)), el("td.r", money(c.pending)), el("td.r", c.budget === null ? "No limit" : money(c.budget)), el("td.r", c.budget === null ? "" : money(c.budget - c.approved)))))))));
}

/* ================================================================== powers */
async function powers() {
  const body = el("tbody"), amountIn = el("input.in", { inputmode: "decimal", placeholder: "Amount in Rs.", "aria-label": "Amount", oninput: draw }), q = el("input.in", { type: "search", placeholder: "Search clause or kind of work", "aria-label": "Search", oninput: draw });
  function draw() {
    const a = number(amountIn.value), w = q.value.toLowerCase().split(/\s+/);
    body.replaceChildren(...S.clauses.filter((c) => w.every((x) => (c.clause + " " + c.nature).toLowerCase().includes(x))).map((c) => el("tr", el("td", el("b", c.clause)), el("td", { style: "min-width:260px" }, c.nature, c.note && el("div.small.dim", c.note)),
      S.authorities.map((x) => { const max = c.max[x.id], ok = a && x.id in c.max && (max === null || max >= a); return el("td.r", { style: ok ? "background:var(--good-bg)" : "" }, c.limits[x.id]); }), el("td.r", c.budget))));
  }
  draw();
  frame("powers", el("h1", "Book of Financial Powers"), el("p.dim", "Type an amount to see in green who may approve it."), el("div.filters", { style: "grid-template-columns:2fr 1fr" }, q, amountIn),
    el("div.card.scroll", el("table.d", el("thead", el("tr", el("th", "Clause"), el("th", "Nature"), S.authorities.map((a) => el("th.r", a.title)), el("th.r", "Yearly budget"))), body)));
}

/* ================================================================== settings */
async function settings() {
  const c = S.config;
  const put = async (changes, text = "Saved") => { S.config = await api("settings", { changes }); toast(text); settings(); };
  const service = (which, name, job, where) => {
    const has = c[which], keyIn = el("input.in", { type: "password", autocomplete: "off", placeholder: has ? "Key is set. Paste a new one to replace it." : "Paste the key here", "aria-label": name + " key" });
    const model = el("input.in", { value: c[which + "_model"], list: which + "-models", "aria-label": name + " model" }), opts = el("datalist", { id: which + "-models" });
    return el("div.card", { style: "margin-bottom:1rem" }, el("div.line", el("h2.grow", name), el("span.tag" + (has ? ".good" : ".warn"), has ? "Key set" : "No key")), el("p.dim.small", job, " ", el("a", { href: "https://" + where, target: "_blank", rel: "noopener" }, "Get a key")),
      el("label.f", el("span", "Key"), keyIn), el("label.f", el("span", "Model"), model, opts),
      el("div.line", btn("Save", null, () => put({ [which + "_model"]: model.value, ...(keyIn.value.trim() ? { [which + "_key"]: keyIn.value } : {}) }).catch(fail), "main"),
        has && btn("Test the key", null, async (e) => { const b = e.currentTarget; b.disabled = true; try { const l = await api("models/" + which); opts.replaceChildren(...l.map((m) => el("option", { value: m }))); toast(l.includes(model.value) || /latest/.test(model.value) ? "The key works." : `The key works, but “${model.value}” is not in its list. Pick a model from the list.`, !l.includes(model.value) && !/latest/.test(model.value)); } catch (x) { fail(x); } b.disabled = false; })));
  };
  const standing = el("textarea.in", { rows: 5, value: c.standing, placeholder: "One instruction on each line, for example:\nCall the office “Civil Works Division HESCO Hyderabad”.\nAlways mention that rates follow the prevailing market." });
  const theme = localStorage.getItem("theme") || "auto";
  frame("settings", el("h1", "Settings"),
    el("div.card", { style: "margin:1rem 0" }, el("h2", "Appearance"), el("div.seg", { role: "group" }, [["auto", "Same as device"], ["light", "Light"], ["dark", "Dark"]].map(([k, l]) => el("button", { type: "button", "aria-pressed": String(k === theme), onclick: () => { window.setTheme(k); settings(); } }, l)))),
    service("openai", "GPT (OpenAI)", "Writes and improves the documents. If it has no key, Gemini writes too.", "platform.openai.com/api-keys"),
    service("gemini", "Gemini (Google)", "Reads photos and handwriting. If it has no key, GPT reads them too.", "aistudio.google.com/apikey"),
    el("div.card", { style: "margin-bottom:1rem" }, el("h2", "Standing instructions"), el("p.dim.small", "The assistant follows these in every document."), standing, el("div", { style: "margin-top:.7rem" }, btn("Save", null, () => put({ standing: standing.value }).catch(fail), "main"))),
    el("div.card", el("h2", "Backup"), el("p.dim.small", "All documents, earlier versions and the register in one ZIP. Keys are not included."), btn("Download backup", "load", () => download("/api/backup"))),
    !c.pdf && el("div.note.warn", { style: "margin-top:1rem" }, "LibreOffice is not installed on the server, so PDF files and page counts are not available. Word files work."));
}

route();
