// The (i) explanations (.info > .tip): shown in one box on top of the page, placed next to the (i). Drawn inside
// their panel they were cut off: the panels hide what goes past their edge and blur what is behind them, which
// also keeps position: fixed inside them. Plain DOM, no framework.
export function installTips() {
  if (window.__auroraTips) return;
  window.__auroraTips = true;
  let box = null, owner = null;
  const hide = () => { if (box) box.hidden = true; owner = null; };
  const show = (info) => {
    const tip = info.querySelector(".tip");
    if (!tip || !tip.textContent.trim()) return;
    if (!box) {
      box = document.createElement("div");
      box.className = "tipfloat"; box.setAttribute("role", "tooltip"); box.setAttribute("data-no-tr", "");
      document.body.appendChild(box);
    }
    owner = info;
    box.innerHTML = tip.innerHTML;
    box.hidden = false;
    const r = info.getBoundingClientRect(), m = 10;
    box.style.maxWidth = Math.min(360, innerWidth - 2 * m) + "px";
    box.style.left = "0px"; box.style.top = "0px";
    const b = box.getBoundingClientRect();
    const left = Math.max(m, Math.min(r.left - 14, innerWidth - b.width - m));
    const below = r.bottom + 10, above = r.top - 10 - b.height;
    box.style.left = left + "px";
    box.style.top = (below + b.height <= innerHeight - m || above < m ? below : above) + "px";
  };
  document.addEventListener("mouseover", (e) => {
    const i = e.target.closest && e.target.closest(".info");
    if (i && i !== owner) show(i); else if (!i && owner && document.activeElement !== owner && !(box && box.contains(e.target))) hide();
  });
  document.addEventListener("focusin", (e) => { const i = e.target.closest && e.target.closest(".info"); if (i) show(i); });
  document.addEventListener("focusout", (e) => { if (e.target === owner) hide(); });
  document.addEventListener("scroll", hide, true);
  addEventListener("resize", hide);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
  document.documentElement.classList.add("tipped");
}
