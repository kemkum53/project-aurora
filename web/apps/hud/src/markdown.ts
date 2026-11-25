// The memory notes in markdown. marked is the hub's copy (/static/marked.min.js, loaded by index.html); without it
// the note shows as plain text.
declare global { interface Window { marked?: { parse: (s: string) => string } } }

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

export function renderMd(body: string): string {
  // Basic Memory notes: "- [category] text #tag" observations and [[Wiki links]].
  const src = body.replace(/^- \[([^\]]+)\] /gm, "- <span class=\"cat\">$1</span> ")
    .replace(/(^|\s)#([\p{L}\p{N}_-]+)/gu, "$1<span class=\"tag\">#$2</span>")
    .replace(/\[\[([^\]]+)\]\]/g, (_m, t) => `<a data-wl="${esc(t)}">${esc(t)}</a>`);
  return window.marked ? cleanHtml(window.marked.parse(src)) : `<pre>${esc(body)}</pre>`;
}

// Notes can hold text from anywhere (mail, the web, the assistant), so the rendered markdown is cut down
// to plain formatting: no scripts, no event handlers, no styles, links only to http(s), images only from here.
const MD_TAGS = new Set(["A", "B", "BLOCKQUOTE", "BR", "CODE", "DEL", "DIV", "EM", "H1", "H2", "H3", "H4", "H5",
  "H6", "HR", "I", "IMG", "LI", "OL", "P", "PRE", "S", "SPAN", "STRONG", "TABLE", "TBODY", "TD", "TH", "THEAD", "TR",
  "UL", "INPUT"]);
const MD_ATTRS: Record<string, string[]> = { A: ["href", "data-wl", "title"], IMG: ["src", "alt", "title"], SPAN: ["class"],
  INPUT: ["type", "checked", "disabled"], TD: ["align"], TH: ["align"], OL: ["start"], CODE: ["class"] };

export function cleanHtml(html: string): string {
  const t = document.createElement("template");
  t.innerHTML = html;
  const walk = (node: Element | DocumentFragment) => {
    for (const el of [...node.children]) {
      if (!MD_TAGS.has(el.tagName) || (el.tagName === "INPUT" && el.getAttribute("type") !== "checkbox")) {
        el.replaceWith(document.createTextNode(el.textContent || "")); continue;
      }
      const keep = MD_ATTRS[el.tagName] || [];
      for (const a of [...el.attributes]) if (!keep.includes(a.name)) el.removeAttribute(a.name);
      if (el.tagName === "A" && el.hasAttribute("href")) {
        if (/^https?:\/\//i.test(el.getAttribute("href") || "")) { el.setAttribute("target", "_blank"); el.setAttribute("rel", "noopener noreferrer"); }
        else el.removeAttribute("href");
      }
      if (el.tagName === "IMG" && !/^\/(?![/\\])/.test(el.getAttribute("src") || "")) el.removeAttribute("src");
      if (el.tagName === "INPUT") el.setAttribute("disabled", "");
      walk(el);
    }
  };
  walk(t.content);
  return t.innerHTML;
}
