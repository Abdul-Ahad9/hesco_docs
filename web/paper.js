// The document on screen. Every text on it can be typed over; it looks like the printed page.
import { el, icon, amount, number, qty } from "./lib.js";

const at = (o, path) => path.split(".").reduce((x, k) => (x == null ? x : x[k]), o);
export function put(o, path, v) { const k = path.split("."), last = k.pop(); (k.length ? at(o, k.join(".")) : o)[last] = v; }
export { at };

/* ------------------------------------------------ text with **bold**, *italic* and {TOKENS} */
const TOK = /(accord (?:the )?approval (?:for|of) \{NATURE\}|[Cc]lause \{CLAUSE\}|\{(?:AMOUNT_SHORT|AMOUNT|CLAUSE|NATURE|AUTHORITY)\})/;
function tokenText(raw, info) {
  const t = info.tokens || {};
  if (raw.startsWith("accord")) return "accord " + (info.accord || "approval for ____");
  if (/^clause/i.test(raw)) return raw.slice(0, 6) + (info.many ? "s " : " ") + (t.CLAUSE || "____");
  return t[raw.slice(1, -1)] || "____";
}
function nodes(text, info) {
  const plain = (s) => s.split(TOK).filter(Boolean).map((p) => {
    if (!TOK.test(p)) return p;
    const bold = p.startsWith("{AMOUNT");
    return el("span.tok", { contenteditable: "false", "data-raw": p, title: "Filled in by the program. Click to change it.", style: bold ? "font-weight:700" : "" }, tokenText(p, info));
  });
  return (text || "").split(/(\*\*.+?\*\*|\*.+?\*)/).filter(Boolean).flatMap((p) => {
    if (p.startsWith("**") && p.endsWith("**") && p.length > 4) return el("b", plain(p.slice(2, -2)));
    if (p.startsWith("*") && p.endsWith("*") && p.length > 2) return el("i", plain(p.slice(1, -1)));
    return plain(p);
  });
}
export function read(node) {
  let out = "";
  for (const n of node.childNodes) {
    if (n.nodeType === 3) { out += n.data; continue; }
    if (n.nodeType !== 1) continue;
    if (n.dataset.raw) out += n.dataset.raw;
    else if (n.tagName === "BR") out += " ";
    else {
      const t = read(n), m = /^(B|STRONG)$/.test(n.tagName) ? "**" : /^(I|EM)$/.test(n.tagName) ? "*" : "";
      const [, a, mid, z] = t.match(/^(\s*)([\s\S]*?)(\s*)$/);
      out += m && mid ? a + m + mid + m + z : /^(DIV|P)$/.test(n.tagName) ? " " + t : t;
    }
  }
  return out.replace(/[\u00a0\n]/g, " ").replace(/\*\*\*\*/g, "");
}

/* ------------------------------------------------ building the page */
// ctx: { data, info, touch(structural), redraw(focusPath, end), ask(path), details(), units, workers }
export function paper(kind, ctx) {
  const { data } = ctx;
  const field = (path, o = {}) => {
    const v = at(data, path), num = o.num;
    const e = el((o.tag || "span") + (o.cls ? "." + o.cls : ""), {
      contenteditable: "true", "data-p": path, "data-ph": o.ph || "", spellcheck: "true", role: "textbox", "aria-label": o.label || o.ph || path,
      oninput: () => { put(data, path, num ? number(e.textContent) : o.rich ? read(e).trim() : e.textContent.replace(/\s+/g, " ").trim()); ctx.touch(); },
      onblur: () => { if (num) e.textContent = show(at(data, path)); else if (!e.textContent.trim()) e.textContent = ""; },
      onkeydown: (ev) => keys(ev, e, path, o),
      onpaste: (ev) => { ev.preventDefault(); document.execCommand("insertText", false, ev.clipboardData.getData("text/plain").replace(/\s+/g, " ")); },
    });
    const show = (x) => (num === "money" ? (x ? amount(x) : "") : num ? (x ? qty(x) : "") : String(x));
    if (o.rich) e.append(...nodes(v, ctx.info)); else e.textContent = show(v);
    return e;
  };
  const isPara = (p) => /^paragraphs_(before|after)\.\d+$/.test(p);
  function keys(ev, e, path, o) {
    const [list, i] = [path.replace(/\.\d+$/, ""), +path.split(".").pop()];
    if (ev.key === "Enter") {
      ev.preventDefault();
      if (isPara(path)) {
        const sel = getSelection(), r = document.createRange();
        if (!sel.rangeCount) return;
        r.selectNodeContents(e); r.setStart(sel.getRangeAt(0).endContainer, sel.getRangeAt(0).endOffset);
        const rest = read(r.cloneContents()).trim(); r.deleteContents();
        at(data, list).splice(i, 1, read(e).trim(), rest); ctx.touch(true); ctx.redraw(`${list}.${i + 1}`);
      } else next(e);
    } else if (ev.key === "Backspace" && isPara(path) && !e.textContent && at(data, list).length > 1) {
      ev.preventDefault(); at(data, list).splice(i, 1); ctx.touch(true); ctx.redraw(`${list}.${Math.max(0, i - 1)}`, true);
    } else if (o.rich === undefined && (ev.ctrlKey || ev.metaKey) && /^[bi]$/i.test(ev.key)) ev.preventDefault();
  }
  function next(e) {
    const all = [...e.closest(".paper").querySelectorAll("[contenteditable=true]")], n = all[all.indexOf(e) + 1];
    if (n) { n.focus(); getSelection().selectAllChildren(n); }
  }
  const change = (fn, focus, end) => () => { fn(); ctx.touch(true); ctx.redraw(focus, end); };
  const move = (list, i, d) => () => { const l = at(data, list); l.splice(i + d, 0, l.splice(i, 1)[0]); ctx.touch(true); ctx.redraw(`${list}.${i + d}`); };
  const tool = (ic, title, fn, text, cls) => el("button" + (cls ? "." + cls : ""), { type: "button", title, "aria-label": title, onmousedown: (e) => e.preventDefault(), onclick: fn }, icon(ic), text);
  const add = (label, fn) => el("button.chip", { type: "button", onclick: fn }, icon("plus"), label);
  const bin = (title, fn) => el("td.x", el("button", { type: "button", title, "aria-label": title, onclick: fn }, icon("bin")));
  const h = { field, change, move, tool, add, bin };
  const page = { noting, labour, voucher }[kind](ctx, h);
  page.addEventListener("click", (e) => { if (e.target.closest(".tok")) ctx.details(); });
  return page;
}

/* ------------------------------------------------ noting sheet */
function noting({ data, info, touch, ask }, { field, change, move, tool, add, bin }) {
  let n = 0;
  const point = (list) => data[list].map((_, i) => {
    const path = `${list}.${i}`, l = data[list];
    return el("div.blk.pt", { "data-n": ++n + ".", "data-blk": path },
      field(path, { tag: "div", rich: true, ph: "Write this point", label: "Point " + n }),
      el("div.tools", tool("chat", "Ask the assistant about this point", () => ask(path), "Ask", "ai"),
        i > 0 && tool("up", "Move up", move(list, i, -1)), i < l.length - 1 && tool("down", "Move down", move(list, i, 1)),
        tool("plus", "Add a point below", change(() => l.splice(i + 1, 0, ""), `${list}.${i + 1}`)),
        tool("bin", "Delete this point", change(() => l.splice(i, 1)))));
  });
  const addPoint = (list) => el("div.addbar.screen", add("Add a point", change(() => data[list].push(""), `${list}.${data[list].length}`)));
  const secs = data.sections, multi = secs.filter((s) => s.items.length).length > 1, cited = info.many || data.clauses.length > 1;
  const newItem = () => ({ description: "", quantity: 1, unit: "No.", rate: 0, clause: "" });
  let table;
  if (!secs.length) {
    table = el("div.addbar.screen", { style: "align-items:center" }, "One lump-sum amount: Rs.",
      el("input.q", { style: "width:8em", inputmode: "decimal", "aria-label": "Lump-sum amount", value: data.lump_sum || "", oninput: (e) => { data.lump_sum = number(e.target.value); touch(); } }),
      add("Use a list of items instead", change(() => secs.push({ title: "", items: [newItem()] }), "sections.0.items.0.description")));
  } else {
    let letter = 0;
    const rows = secs.flatMap((s, si) => {
      const L = String.fromCharCode(65 + (letter++ % 26)), sum = s.items.reduce((a, i) => a + i.quantity * i.rate, 0);
      return [
        el("tr", { "data-blk": `sections.${si}` }, el("td.l.b", { colspan: 5 }, multi ? L + ". " : "", field(`sections.${si}.title`, { ph: secs.length > 1 ? "Name of the building or part of the work" : "Heading (optional)" })),
          secs.length > 1 && bin("Delete this section", change(() => secs.splice(si, 1)))),
        ...s.items.map((it, i) => {
          const p = `sections.${si}.items.${i}`;
          return el("tr", { "data-blk": p }, el("td", String(i + 1).padStart(2, "0")), el("td.l", field(p + ".description", { tag: "div", ph: "Item" }),
            cited && el("select.screen", { "aria-label": "Clause of this item", onchange: (e) => { it.clause = e.target.value; touch(); } },
              el("option", { value: "" }, "all clauses"), [...new Set([...data.clauses, it.clause].filter(Boolean))].map((c) => el("option", { value: c, selected: c === it.clause }, "clause " + c)))),
            el("td", field(p + ".quantity", { num: "qty", ph: "0" }), " ", field(p + ".unit", { ph: "unit" })), el("td", field(p + ".rate", { num: "money", ph: "rate" })),
            el("td", { "data-amt": p }, amount(it.quantity * it.rate)), bin("Delete this item", change(() => s.items.splice(i, 1))));
        }),
        el("tr.screen", el("td.l", { colspan: 5, style: "border:0" }, add("Add an item", change(() => s.items.push(newItem()), `sections.${si}.items.${s.items.length}.description`)))),
        multi && el("tr.b", el("td"), el("td.l.b", { colspan: 3 }, `Sub-Total (${L})`), el("td.b", { "data-sum": si }, amount(sum))),
      ];
    });
    table = el("div", el("div.intro", field("table_intro", { ph: "The estimated expenditure is as under:" })),
      el("div.tablebox", el("table.t.wide", el("thead", el("tr", ["S No.", "Description of Item", "Quantity", "Rate (Rs.)", "Amount (Rs.)"].map((x, i) => el("th", { style: `width:${[7, 45, 15, 15, 18][i]}%` }, x)), el("th.x"))),
        el("tbody", rows, el("tr", el("td"), el("td.l.b", { colspan: 3 }, multi ? "Grand Total" : "Total"), el("td.b", { "data-total": "" }, "Rs. " + info.total_text))))),
      el("div.addbar.screen", add("Add a section", change(() => secs.push({ title: "", items: [newItem()] }), `sections.${secs.length}.title`))));
  }
  const before = point("paragraphs_before"), after = point("paragraphs_after");
  return el("div.paper.noting", el("div.head", el("img", { src: "logo.png", alt: "HESCO" }), "NOTING SHEET"), el("div.rule"),
    el("div.body", el("div.blk.pt.subj", { "data-n": "Subject:", "data-blk": "subject" }, field("subject", { tag: "div", ph: "Approval for …" }),
      el("div.tools", tool("chat", "Ask the assistant about the subject", () => ask("subject"), "Ask", "ai"))),
      before, addPoint("paragraphs_before"), table, after, addPoint("paragraphs_after"),
      el("div.sign.sup", field("prepared_by", { ph: "Supervisor (Civil)" })), el("div", { "data-chain": n }, chain(info, n))));
}
const chain = (info, n) => (info.chain || []).map((t, i) => el("div.sign.blk", { "data-n": n + i + 1 + "." }, t));

/* ------------------------------------------------ labour receipt */
function labour({ data, info, touch, workers, units }, { field, change, add, bin }) {
  const b = (p, ph) => field(p, { cls: "f1", ph });
  const small = (r, k) => el("input.q", { inputmode: "decimal", "aria-label": k, value: r[k] || "", oninput: (e) => { r[k] = number(e.target.value); touch(); } });
  const table = data.rows.map((r, i) => el("tr", { "data-blk": `rows.${i}` }, el("td", i + 1), el("td.l", field(`rows.${i}.description`, { tag: "div", ph: "Work" }), field(`rows.${i}.period`, { tag: "div", cls: "screen", ph: "dates (optional)" })),
    el("td", el("span.screen", small(r, "labourers"), " ", el("select", { "aria-label": "Unit", onchange: (e) => { r.unit = e.target.value; touch(); } },
      [...new Set([...workers, ...units, r.unit])].map((u) => el("option", { selected: u === r.unit }, u))), " × ", small(r, "days"), " days")),
    el("td", field(`rows.${i}.rate`, { num: "money", ph: "rate" })), el("td", { "data-row": i }, amount(info.rows?.[i]?.amount || 0)),
    bin("Delete this row", change(() => data.rows.splice(i, 1)))));
  return el("div.paper.receipt", el("h3", "HAND RECEIPT"), el("p.f1", "Date: ", field("date", { ph: "___ / ___ / 20___" })),
    el("p.just", "I, ", b("receiver_name", "name of the labourer"), el("b", " S/o "), b("father_name", "father’s name"), ", holder of ", el("b", "CNIC No. "), b("cnic", "____________________"),
      ", hereby acknowledge having received a sum of ", el("b", { "data-words": "" }, `Rs. ${info.total_text} (${info.words})`), " from ", b("payer_text", "who paid"), ", on account of ", el("b", "labour charges"), " for ",
      field("work_text", { ph: "carrying out excavation work at …", rich: true }), el("span", { "data-hastable": "" }, info.table ? ", as detailed below:" : ".")),
    el("div.tablebox", el("table.t.wide", el("thead", el("tr", ["S. No.", "Description of Work", "Quantity", "Rate (Rs.)", "Amount (Rs.)"].map((x, i) => el("th", { style: `width:${[8, 30, 33, 13, 16][i]}%` }, x)), el("th.x"))),
      el("tbody", table, el("tr", el("td.rt.b", { colspan: 4 }, "Total Amount Received (Rs.)"), el("td.b", { "data-total": "plain" }, info.total_text))))),
    el("div.addbar.screen", add("Add a row", change(() => data.rows.push({ description: "Labour charges", labourers: 1, unit: "Labourer", days: 1, rate: 0, period: "" }), `rows.${data.rows.length}.description`)),
      el("span", { "data-tablenote": "" }, info.table ? "" : "A single lump sum prints without this table.")),
    el("p.just", { style: "margin-top:18px" }, field("statement")), el("p", field("closing", { cls: "f1" })),
    el("div", { style: "margin-top:46px" }, el("p.sg", el("b", "Receiver’s Signature / Thumb Impression: "), "____________________"), ["Name", "S/o", "CNIC No."].map((x) => el("p.sg", el("b", x + ": "), el("span", { "data-same": x })))),
    el("div", { style: "margin-top:46px" }, el("p.sg", el("b", "Payer’s Signature: "), "____________________"), el("p.sg", el("b", "Name: "), field("payer_signature_name"))));
}

/* ------------------------------------------------ HESCO hand receipt */
function voucher({ data, info }, { field, change, move, add, bin }) {
  const gs = data.groups, blank = () => ({ date: "", cm_no: "-", firm: "", amount: 0 });
  const rows = gs.flatMap((g, gi) => {
    const span = g.entries.length || 1;
    const lead = (td) => [el("td", { rowspan: span }, gi + 1), ...td];
    const body = (g.entries.length ? g.entries : [null]).map((e, i) => {
      const p = `groups.${gi}.entries.${i}`;
      const cells = e ? [el("td", field(p + ".date", { ph: "dd.mm.yy" })), el("td", field(p + ".cm_no", { ph: "no." })), el("td.l", field(p + ".firm", { tag: "div", rich: true, ph: "Shop or firm" }))] : [el("td"), el("td"), el("td.l.screen", "No bill yet")];
      const desc = i === 0 && el("td.l", { rowspan: span, "data-blk": `groups.${gi}` }, field(`groups.${gi}.description`, { tag: "div", ph: "Approval for …" }));
      const tail = [desc, el("td.b", e ? field(p + ".amount", { num: "money", ph: "amount" }) : ""), e ? bin("Delete this bill", change(() => g.entries.splice(i, 1))) : bin("Delete this approval", change(() => gs.splice(gi, 1)))];
      return el("tr", { "data-blk": p }, i === 0 ? lead(cells) : cells, tail);
    });
    return [...body, el("tr.screen", el("td", { colspan: 6, class: "l", style: "border:0" }, el("div.line",
      add(`Add a vendor to approval ${gi + 1}`, change(() => g.entries.push(blank()), `groups.${gi}.entries.${g.entries.length}.firm`)), el("span", { "data-gsum": gi }),
      gi > 0 && el("button.chip", { type: "button", onclick: move("groups", gi, -1) }, icon("up"), "Move up"),
      gs.length > 1 && el("button.chip", { type: "button", onclick: change(() => gs.splice(gi, 1)) }, icon("bin"), "Delete approval"))))];
  });
  return el("div.paper.voucher", el("div.co", el("img", { src: "logo.png", alt: "" }), "HYDERABAD ELECTRIC SUPPLY COMPANY (WAPDA)"),
    el("div.line", { style: "gap:1.6rem" }, el("span", "Voucher No: ", field("voucher_no", { ph: "___________" })), el("span", "Dated: ", field("dated", { ph: "___________" })), el("span", "Division: ", field("division", { ph: "division" }))),
    el("div", "Sub-Division: ", field("sub_division", { ph: "sub-division" })), el("h3", "HAND RECEIPT"), el("div", "1.  Pay by Cash"), el("div", "2.  Pay by Cheque"),
    el("div", "3.  Pay by me   ", field("pay_by_me", { cls: "f1", ph: "payee" })), el("p", { style: "margin-top:12px" }, "Received payment through ", field("paid_through", { ph: "office" }), ", the sum of ", el("b", { "data-words": "" }, `Rs. ${info.total_text} (${info.words})`), "."),
    el("p", "Name of work or purpose for which the payment is made: ", field("purpose", { ph: "purpose" })),
    el("div.tablebox", el("table.t.wide", el("thead", el("tr", ["S. No", "Date", "CM#", "M/s", "Description", "Amount"].map((x, i) => el("th", { style: `width:${[7, 10, 8, 31, 30, 14][i]}%` }, x)), el("th.x"))),
      el("tbody", rows, el("tr", el("td.rt.b", { colspan: 5 }, "Total Expenditure (Rs.)"), el("td.b", { "data-total": "plain" }, info.total_text))))),
    el("div.addbar.screen", add("Add another approval", change(() => gs.push({ description: "", entries: [blank()], register_id: "" }), `groups.${gs.length}.description`))),
    el("div", { style: "margin-top:50px" }, field("signatory", { cls: "f1", ph: "signatory" }), el("div", "Signature of Payee"), el("div.paybox")));
}

/* ------------------------------------------------ worked-out values, without redrawing */
export function refresh(page, data, info) {
  const all = (s, f) => page.querySelectorAll(s).forEach(f);
  all(".tok", (t) => { const x = tokenText(t.dataset.raw, info); if (t.textContent !== x) t.textContent = x; });
  all("[data-amt]", (e) => { const i = at(data, e.dataset.amt); if (i) e.textContent = amount(i.quantity * i.rate); });
  all("[data-sum]", (e) => { const s = data.sections[e.dataset.sum]; if (s) e.textContent = amount(s.items.reduce((a, i) => a + i.quantity * i.rate, 0)); });
  all("[data-gsum]", (e) => { const g = data.groups[e.dataset.gsum]; if (g) e.textContent = `${g.entries.length} bill${g.entries.length === 1 ? "" : "s"}, ${amount(g.entries.reduce((a, x) => a + x.amount, 0))}`; });
  all("[data-row]", (e) => { e.textContent = amount(info.rows?.[e.dataset.row]?.amount || 0); });
  all("[data-total]", (e) => { e.textContent = (e.dataset.total ? "" : "Rs. ") + info.total_text; });
  all("[data-words]", (e) => { e.textContent = `Rs. ${info.total_text} (${info.words})`; });
  all("[data-hastable]", (e) => { e.textContent = info.table ? ", as detailed below:" : "."; });
  all("[data-tablenote]", (e) => { e.textContent = info.table ? "" : "This receipt prints without the table."; });
  all("[data-same]", (e) => { e.textContent = { Name: data.receiver_name, "S/o": data.father_name, "CNIC No.": data.cnic || "____________________" }[e.dataset.same]; });
  all("[data-chain]", (e) => e.replaceChildren(...chain(info, +e.dataset.chain)));
}

// Marks what the assistant changed.
export function highlight(page, before, after) {
  page.querySelectorAll(".new").forEach((e) => e.classList.remove("new"));
  if (!before) return null;
  const old = new Set();
  (function walk(x) { if (x && typeof x === "object") Object.values(x).forEach(walk); else old.add(String(x)); })(before);
  let first = null;
  page.querySelectorAll("[data-p]").forEach((e) => {
    const v = at(after, e.dataset.p), same = at(before, e.dataset.p);
    if (v !== same && !old.has(String(v)) && String(v)) { e.classList.add("new"); first ||= e; }
  });
  return first;
}
