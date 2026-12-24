"use strict";
// Renderizador Markdown ligero y puro, extraído de app.js (Fase 3).
// Devuelve HTML seguro: escapa todo antes de aplicar formato inline.
window.markdownRender = (() => {
  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdown(raw) {
    if (!raw) return "";
    const text = String(raw);
    const codeBlocks = [];
    const withPlaceholders = text.replace(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g, (_, lang, code) => {
      const idx = codeBlocks.length;
      codeBlocks.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
      return `\u0000CODEBLOCK_${idx}\u0000`;
    });

    const formatInline = (line) => {
      let s = escapeHtml(line);
      s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>");
      s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      s = s.replace(/(^|[^\*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
      s = s.replace(
        /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
        '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
      );
      s = s.replace(
        /(^|[\s(>])(https?:\/\/[^\s<)]+)/g,
        '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>'
      );
      return s;
    };

    const lines = withPlaceholders.split("\n");
    const tableCells = (line) => {
      const trimmed = line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "");
      return trimmed.split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g, "|"));
    };
    const htmlParts = [];
    let inUl = false;
    let inOl = false;

    const closeLists = () => {
      if (inUl) { htmlParts.push("</ul>"); inUl = false; }
      if (inOl) { htmlParts.push("</ol>"); inOl = false; }
    };

    for (let index = 0; index < lines.length; index++) {
      const trimmed = lines[index].trim();
      if (!trimmed) { closeLists(); continue; }
      const cbMatch = trimmed.match(/^\u0000CODEBLOCK_(\d+)\u0000$/);
      if (cbMatch) {
        closeLists();
        htmlParts.push(codeBlocks[Number(cbMatch[1])] || "");
        continue;
      }
      if (trimmed.includes("|") && lines[index + 1]?.includes("|")) {
        const headings = tableCells(trimmed);
        const separators = tableCells(lines[index + 1]);
        if (headings.length === separators.length && separators.every(cell => /^:?-{3,}:?$/.test(cell))) {
          closeLists();
          const alignments = separators.map(cell =>
            cell.endsWith(":") ? (cell.startsWith(":") ? "center" : "right") : "left"
          );
          const renderRow = (cells, tag) => headings.map((_, column) =>
            `<${tag}${tag === "th" ? ' scope="col"' : ""} style="text-align:${alignments[column]}">${formatInline(cells[column] || "")}</${tag}>`
          ).join("");
          htmlParts.push(`<table tabindex="0"><thead><tr>${renderRow(headings, "th")}</tr></thead><tbody>`);
          index++;
          while (lines[index + 1]?.includes("|")) {
            const row = lines[index + 1].trim();
            if (/^(?:#{1,6}\s|[-*•]\s|\d+[.)]\s)/.test(row)) break;
            htmlParts.push(`<tr>${renderRow(tableCells(row), "td")}</tr>`);
            index++;
          }
          htmlParts.push("</tbody></table>");
          continue;
        }
      }
      const ulMatch = trimmed.match(/^[-*•]\s+(.+)$/);
      if (ulMatch) {
        if (inOl) { htmlParts.push("</ol>"); inOl = false; }
        if (!inUl) { htmlParts.push("<ul>"); inUl = true; }
        htmlParts.push(`<li>${formatInline(ulMatch[1])}</li>`);
        continue;
      }
      const olMatch = trimmed.match(/^\d+[.)]\s+(.+)$/);
      if (olMatch) {
        if (inUl) { htmlParts.push("</ul>"); inUl = false; }
        if (!inOl) { htmlParts.push("<ol>"); inOl = true; }
        htmlParts.push(`<li>${formatInline(olMatch[1])}</li>`);
        continue;
      }
      closeLists();
      const hMatch = trimmed.match(/^#{1,4}\s+(.+)$/);
      if (hMatch) {
        htmlParts.push(`<p><strong>${formatInline(hMatch[1])}</strong></p>`);
      } else {
        htmlParts.push(`<p>${formatInline(trimmed)}</p>`);
      }
    }
    closeLists();
    return htmlParts.join("");
  }

  return renderMarkdown;
})();
