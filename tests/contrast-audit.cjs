"use strict";
// Runs inside the page. Measures what is painted, independently from static/readable-colors.js.
module.exports = function audit(scope) {
  const pixel = document.createElement("canvas").getContext("2d", {willReadFrequently:true});
  const rgba = css => {
    pixel.clearRect(0, 0, 1, 1);
    pixel.fillStyle = "#000";
    pixel.fillStyle = css;
    pixel.fillRect(0, 0, 1, 1);
    const [r,g,b,a] = pixel.getImageData(0, 0, 1, 1).data;
    return [r,g,b,a/255];
  };
  const over = (top, base) => [0,1,2].map(i => top[i]*top[3] + base[i]*(1-top[3])).concat(1);
  const light = color => color.slice(0,3).map(v => v/255)
    .map(v => v <= .04045 ? v/12.92 : ((v+.055)/1.055)**2.4)
    .reduce((sum,v,i) => sum + v*[.2126,.7152,.0722][i], 0);
  const ratio = (a,b) => { const [x,y] = [light(a),light(b)].sort((m,n) => n-m); return (x+.05)/(y+.05); };
  const chain = el => el ? [el, ...chain(el.matches("dialog") ? null : el.parentElement)] : [];
  // Opacity of an ancestor blends the whole control with whatever is behind it.
  const fill = el => chain(el).reverse().reduce((base,node) => {
    const own = rgba(getComputedStyle(node).backgroundColor);
    own[3] *= Number(getComputedStyle(node).opacity);
    return over(own, base);
  }, [255,255,255,1]);
  const fade = el => chain(el).reduce((sum,node) => sum*Number(getComputedStyle(node).opacity), 1);
  const paint = (css, el, base) => { const color = rgba(css); color[3] *= fade(el); return over(color, base); };
  const name = el => el.id ? "#"+el.id : (el.name ? `[name=${el.name}]` : el.tagName.toLowerCase()+"."+el.classList[0]);
  const rows = [];
  const add = (el, kind, value, need) => rows.push({el:name(el), kind, text:(el.innerText || el.placeholder || "").trim().slice(0,32),
    ratio:Math.floor(value*100)/100, need, ok:value >= need});

  for (const host of document.querySelectorAll(scope)) for (const el of [host, ...host.querySelectorAll("*")]) {
    const style = getComputedStyle(el), box = el.getBoundingClientRect();
    if (!box.width || !box.height || style.visibility !== "visible" || el.closest("svg, option")) continue;
    const field = el.matches("input:not([type=checkbox],[type=range],[type=color]), select, textarea");
    const words = field || [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    const size = parseFloat(style.fontSize), large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
    const inside = fill(el);
    if (words) add(el, "texto", ratio(paint(style.color, el, inside), inside), large ? 3 : 4.5);
    if (field && el.placeholder) add(el, "ayuda", ratio(paint(getComputedStyle(el,"::placeholder").color, el, inside), inside), 4.5);
    if (el.matches("button, select, textarea, input:not([type=checkbox],[type=range])")) {
      const outside = fill(el.parentElement);
      const edge = parseFloat(style.borderTopWidth) && style.borderTopStyle !== "none"
        ? ratio(paint(style.borderTopColor, el, outside), outside) : 1;
      const body = el.type === "color" ? 1 : ratio(inside, outside);
      add(el, "borde", Math.max(edge, body), 3);
    }
  }
  return rows;
};
