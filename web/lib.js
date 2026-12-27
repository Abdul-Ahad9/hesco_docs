// Small helpers shared by all pages.
export const KINDS = {
  noting: ["Noting sheet", "Ask for approval of a work or purchase"],
  labour: ["Labour receipt", "A labourer signs for wages received"],
  voucher: ["HESCO hand receipt", "Claim the bills paid under approvals"],
};

const PATHS = {
  plus: "M12 5v14M5 12h14", x: "M6 6l12 12M18 6L6 18", up: "M12 19V5M6 11l6-6 6 6", down: "M12 5v14M6 13l6 6 6-6",
  undo: "M9 14L4 9l5-5M4 9h10a6 6 0 010 12h-3", redo: "M15 14l5-5-5-5M20 9H10a6 6 0 000 12h3",
  back: "M15 5l-7 7 7 7", save: "M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6", load: "M12 4v11M7 11l5 5 5-5M5 20h14",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 100 6 3 3 0 000-6",
  pen: "M4 20l1-5L16 4l4 4L9 19zM14 6l4 4", bin: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1", send: "M5 12h14M13 6l6 6-6 6", photo: "M4 7h4l2-3h4l2 3h4v13H4zM12 10a3.5 3.5 0 100 7 3.5 3.5 0 000-7",
  clip: "M20 11l-8.5 8.5a5 5 0 01-7-7L13 4a3.3 3.3 0 014.7 4.7l-8.5 8.4a1.6 1.6 0 01-2.3-2.3L14 8",
  sun: "M12 8a4 4 0 100 8 4 4 0 000-8M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19",
  moon: "M20 14A8.5 8.5 0 0110 4a8.5 8.5 0 1010 10z", auto: "M12 3a9 9 0 100 18 9 9 0 000-18M12 3v18",
  check: "M5 13l4 4L19 7", chat: "M4 5h16v11H9l-5 4z", more: "M6 9l6 6 6-6",
};
export function icon(name) {
  const NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true");
  p.setAttribute("d", PATHS[name]); s.append(p); return s;
}

// el("div.card", {onclick}, child, "text", [more])  Text is always text, never HTML.
export function el(spec, props, ...kids) {
  const [tag, ...cls] = spec.split("."), e = document.createElement(tag || "div");
  if (cls.length) e.className = cls.join(" ");
  if (props && (props instanceof Node || typeof props !== "object" || Array.isArray(props))) { kids.unshift(props); props = null; }
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "value" || k === "checked" || k === "disabled" || k === "selected") e[k] = v;
    else if (k === "class") e.className += " " + v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(3).filter((k) => k !== null && k !== undefined && k !== false));
  return e;
}
export const btn = (label, ic, onclick, cls = "", more = {}) =>
  el("button.btn" + (cls ? "." + cls.split(" ").join(".") : ""), { type: "button", onclick, ...more }, ic && icon(ic), label && el("span", label));

export async function api(url, body, opt = {}) {
  const o = { method: opt.method || (body === undefined ? "GET" : "POST"), signal: opt.signal, headers: {} };
  if (body instanceof FormData) o.body = body;
  else if (body !== undefined) { o.body = JSON.stringify(body); o.headers["Content-Type"] = "application/json"; }
  let r;
  try { r = await fetch("/api/" + url, o); } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new Error("The server could not be reached. Check your connection.");
  }
  if (r.status === 401) { window.dispatchEvent(new Event("signin")); throw new Error("Please sign in."); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "Something went wrong. Please try again.");
  return j;
}

export function toast(text, err) {
  const t = el("div.toast" + (err ? ".err" : ""), text);
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), err ? 7000 : 2800);
}
export const fail = (e) => { if (e.name !== "AbortError") { toast(e.message, true); if (!(e instanceof Error) || e.constructor !== Error) console.error(e); } };

export const money = (n) => "Rs. " + Math.round(n).toLocaleString("en-US");
export function amount(n) {
  n = Math.round((+n || 0) * 100) / 100;
  return (n % 1 ? n.toLocaleString("en-US", { minimumFractionDigits: 2 }) : n.toLocaleString("en-US")) + "/-";
}
export const number = (s) => { const n = parseFloat(String(s).replace(/rs\.?/i, "").replace(/[,\s]|\/-/g, "")); return isFinite(n) ? n : 0; };
export const qty = (n) => (n % 1 ? String(n) : String(Math.round(n)).padStart(2, "0"));
export function day(iso, time) {
  if (!iso) return "";
  const [d, t] = iso.split("T"), [y, m, dd] = d.split("-");
  return `${dd}.${m}.${y}` + (time && t ? ", " + t.slice(0, 5) : "");
}
export const clone = (x) => JSON.parse(JSON.stringify(x));

export function download(url) {
  const a = el("a", { href: url, download: "" });
  document.body.append(a); a.click(); a.remove();
}

export function dialog(title, content, { big, buttons = [] } = {}) {
  const d = el("dialog" + (big ? ".big" : ""), { onclick: (e) => { if (e.target === d) d.close(); }, onclose: () => d.remove() },
    el("div.line", el("h2.grow", title), btn("", "x", () => d.close(), "quiet icon", { "aria-label": "Close" })), content,
    buttons.length ? el("div.line", { style: "justify-content:flex-end;margin-top:1rem" }, buttons) : null);
  document.body.append(d); d.showModal(); return d;
}
export function confirm(title, text, yes, act) {
  const d = dialog(title, el("p", text), { buttons: [btn("Cancel", null, () => d.close()), btn(yes, null, () => { d.close(); act(); }, "main")] });
}

// Words that were taken out and put in, as <del> / <ins>.
export function diff(a, b) {
  if (!a) return [el("ins", b)]; if (!b) return [el("del", a)];
  const A = a.split(/\s+/).filter(Boolean), B = b.split(/\s+/).filter(Boolean);
  if (A.length * B.length > 400000) return [el("del", a), " ", el("ins", b)];
  const L = Array.from({ length: A.length + 1 }, () => new Uint16Array(B.length + 1));
  for (let i = A.length - 1; i >= 0; i--) for (let j = B.length - 1; j >= 0; j--)
    L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = []; let i = 0, j = 0, del = [], ins = [], same = [];
  const flush = () => { if (del.length) out.push(el("del", del.join(" ")), " "); if (ins.length) out.push(el("ins", ins.join(" ")), " "); del = []; ins = []; };
  while (i < A.length || j < B.length) {
    if (i < A.length && j < B.length && A[i] === B[j]) { flush(); same = []; while (i < A.length && A[i] === B[j]) { same.push(A[i]); i++; j++; } out.push(same.join(" ") + " "); }
    else if (j >= B.length || (i < A.length && L[i + 1][j] >= L[i][j + 1])) del.push(A[i++]);
    else ins.push(B[j++]);
  }
  flush(); return out;
}
