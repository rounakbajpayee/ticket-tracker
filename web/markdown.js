(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  root.TicketMarkdown = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function escapeHtml(text) {
    return String(text ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function sanitizeUrl(raw) {
    const trimmed = String(raw || "").trim();
    if (!trimmed) return null;
    // Decode basic HTML entities if already escaped
    const unescaped = trimmed
      .replace(/&amp;/g, "&")
      .replace(/&#x2F;/gi, "/");
    // Strip ASCII control chars and whitespace before scheme check
    const compact = unescaped.replace(/[\u0000-\u0020]+/g, "");
    if (/^(https?:\/\/|mailto:)/i.test(compact)) {
      return escapeHtml(unescaped);
    }
    return null;
  }

  function renderInline(rawText) {
    const text = String(rawText ?? "");
    const tokens = [];
    const stash = html => {
      const id = `\u0000MDTOK${tokens.length}\u0000`;
      tokens.push(html);
      return id;
    };

    // 1. Protect inline code spans first (supports ``code`` and `code`)
    let s = text.replace(/``([^`]+?)``|`([^`\n]+?)`/g, (_, dbl, sgl) => {
      const body = dbl !== undefined ? dbl.trim() : sgl;
      return stash(`<code>${escapeHtml(body)}</code>`);
    });

    // 2. Escape remaining raw HTML so no raw tags can survive
    s = escapeHtml(s);

    // 3. Markdown links [label](url) - reject unsafe schemes
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;[^&]*&quot;)?\)/g, (_, label, url) => {
      const safe = sanitizeUrl(url);
      if (!safe) return label;
      const inner = formatEmphasis(label);
      return stash(`<a href="${safe}" target="_blank" rel="noopener noreferrer">${inner}</a>`);
    });

    // 4. Bare http(s) autolinks
    s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, (match, prefix, rawUrl) => {
      let url = rawUrl;
      let trail = "";
      while (/[.,;:!?]$/.test(url)) {
        trail = url.slice(-1) + trail;
        url = url.slice(0, -1);
      }
      const safe = sanitizeUrl(url);
      if (!safe) return match;
      return `${prefix}${stash(`<a href="${safe}" target="_blank" rel="noopener noreferrer">${safe}</a>`)}${trail}`;
    });

    // 5. Emphasis, strong, strikethrough
    s = formatEmphasis(s);

    // 6. Restore stashed HTML tokens
    s = s.replace(/\u0000MDTOK(\d+)\u0000/g, (_, idx) => tokens[Number(idx)] || "");
    return s;
  }

  function formatEmphasis(s) {
    let out = s;
    out = out.replace(/\*\*\*([^*]+?)\*\*\*/g, "<strong><em>$1</em></strong>");
    out = out.replace(/\*\*([^*]+?)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/(^|[^\w])__([^_]+?)__(?=[^\w]|$)/g, "$1<strong>$2</strong>");
    out = out.replace(/~~([^~]+?)~~/g, "<del>$1</del>");
    out = out.replace(/(^|[^*])\*([^*\n]+?)\*(?!\*)/g, "$1<em>$2</em>");
    out = out.replace(/(^|[^\w])_([^_\n]+?)_(?=[^\w]|$)/g, "$1<em>$2</em>");
    return out;
  }

  function splitTableCells(line) {
    let trimmed = line.trim();
    if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
    if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
    return trimmed.split("|").map(cell => cell.trim());
  }

  function parseTableSeparator(line) {
    const trimmed = line.trim();
    if (!trimmed.includes("-")) return null;
    const cells = splitTableCells(trimmed);
    if (cells.length === 0) return null;
    const aligns = [];
    for (const c of cells) {
      if (!/^:?-{3,}:?$/.test(c)) return null;
      if (c.startsWith(":") && c.endsWith(":")) aligns.push("center");
      else if (c.endsWith(":")) aligns.push("right");
      else aligns.push("left");
    }
    return aligns;
  }

  function isBlockStart(lines, i) {
    const line = lines[i];
    if (!line || !line.trim()) return true;
    if (/^\s*(```|~~~)/.test(line)) return true;
    if (/^\s{0,3}#{1,6}\s+/.test(line)) return true;
    if (/^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)) return true;
    if (/^\s{0,3}>\s?/.test(line)) return true;
    if (/^\s*[-*+]\s+/.test(line)) return true;
    if (/^\s*\d+\.\s+/.test(line)) return true;
    if (line.includes("|") && i + 1 < lines.length && parseTableSeparator(lines[i + 1])) return true;
    return false;
  }

  function stripHtmlCommentsOutsideFences(src) {
    const lines = src.replace(/\r\n?/g, "\n").split("\n");
    const out = [];
    let inFence = false;
    let fenceChar = "";
    let inComment = false;

    for (let line of lines) {
      const fenceMatch = line.match(/^\s*(```+|~~~+)/);
      if (!inComment && fenceMatch) {
        const ch = fenceMatch[1][0];
        if (!inFence) {
          inFence = true;
          fenceChar = ch;
        } else if (ch === fenceChar) {
          inFence = false;
          fenceChar = "";
        }
        out.push(line);
        continue;
      }
      if (inFence) {
        out.push(line);
        continue;
      }
      if (inComment) {
        const endIdx = line.indexOf("-->");
        if (endIdx === -1) continue;
        line = line.slice(endIdx + 3);
        inComment = false;
      }
      // Remove single-line HTML comments
      line = line.replace(/<!--[\s\S]*?-->/g, "");
      const startIdx = line.indexOf("<!--");
      if (startIdx !== -1) {
        line = line.slice(0, startIdx);
        inComment = true;
        if (line.trim()) out.push(line);
        continue;
      }
      out.push(line);
    }
    return out;
  }

  function renderBlocks(lines) {
    const html = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      // Blank line
      if (!line.trim()) {
        i++;
        continue;
      }

      // Fenced code block
      const fenceStart = line.match(/^\s*(```+|~~~+)\s*([a-zA-Z0-9_+-]*)/);
      if (fenceStart) {
        const fence = fenceStart[1];
        const fenceChar = fence[0];
        const fenceLen = fence.length;
        const lang = fenceStart[2] || "";
        i++;
        const codeLines = [];
        while (i < lines.length) {
          const closeRe = new RegExp(`^\\s*${fenceChar}{${fenceLen},}\\s*$`);
          if (closeRe.test(lines[i])) {
            i++;
            break;
          }
          codeLines.push(lines[i]);
          i++;
        }
        const cls = lang ? ` class="language-${escapeHtml(lang)}"` : "";
        html.push(`<pre><code${cls}>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
        continue;
      }

      // Horizontal rule
      if (/^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)) {
        html.push("<hr>");
        i++;
        continue;
      }

      // ATX Heading
      const heading = line.match(/^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/);
      if (heading) {
        const level = heading[1].length;
        html.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
        i++;
        continue;
      }

      // Blockquote
      if (/^\s{0,3}>\s?/.test(line)) {
        const quoteLines = [];
        while (i < lines.length && /^\s{0,3}>\s?/.test(lines[i])) {
          quoteLines.push(lines[i].replace(/^\s{0,3}>\s?/, ""));
          i++;
        }
        html.push(`<blockquote>${renderBlocks(quoteLines)}</blockquote>`);
        continue;
      }

      // GFM Table
      if (line.includes("|") && i + 1 < lines.length) {
        const aligns = parseTableSeparator(lines[i + 1]);
        if (aligns) {
          const headers = splitTableCells(line);
          i += 2;
          const rows = [];
          while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
            rows.push(splitTableCells(lines[i]));
            i++;
          }
          const ths = headers
            .map((h, idx) => `<th style="text-align:${aligns[idx] || "left"}">${renderInline(h)}</th>`)
            .join("");
          const trs = rows
            .map(row => {
              const tds = headers
                .map((_, idx) => `<td style="text-align:${aligns[idx] || "left"}">${renderInline(row[idx] ?? "")}</td>`)
                .join("");
              return `<tr>${tds}</tr>`;
            })
            .join("");
          html.push(`<div class="md-table-wrap"><table><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></div>`);
          continue;
        }
      }

      // List (unordered or ordered, supports nested indentation)
      const listMatch = line.match(/^(\s*)([-*+]|\d+\.)\s+(.*)$/);
      if (listMatch) {
        const result = parseList(lines, i);
        html.push(result.html);
        i = result.nextIndex;
        continue;
      }

      // Paragraph (single newlines rendered as <br> like Gitea issues)
      const paraLines = [];
      while (i < lines.length && !isBlockStart(lines, i)) {
        paraLines.push(lines[i]);
        i++;
      }
      if (paraLines.length > 0) {
        html.push(`<p>${paraLines.map(l => renderInline(l)).join("<br>")}</p>`);
      } else {
        i++;
      }
    }

    return html.join("\n");
  }

  function parseList(lines, startIndex) {
    const first = lines[startIndex].match(/^(\s*)([-*+]|\d+\.)\s+(.*)$/);
    const baseIndent = first[1].length;
    const ordered = /^\d+\.$/.test(first[2]);
    const tag = ordered ? "ol" : "ul";
    const items = [];
    let i = startIndex;

    while (i < lines.length) {
      const m = lines[i].match(/^(\s*)([-*+]|\d+\.)\s+(.*)$/);
      if (!m) break;
      const indent = m[1].length;
      const isOrd = /^\d+\.$/.test(m[2]);

      if (indent < baseIndent) break;
      if (indent > baseIndent) {
        // Attach nested list to previous item
        const nested = parseList(lines, i);
        if (items.length > 0) {
          items[items.length - 1].nested += nested.html;
        } else {
          items.push({ html: "", task: false, nested: nested.html });
        }
        i = nested.nextIndex;
        continue;
      }
      if (isOrd !== ordered) break;

      let content = m[3];
      let isTask = false;
      let checked = false;
      const taskMatch = content.match(/^\[([ xX])\]\s+(.*)$/);
      if (!ordered && taskMatch) {
        isTask = true;
        checked = taskMatch[1].toLowerCase() === "x";
        content = taskMatch[2];
      }
      i++;

      // Continuation lines indented past baseIndent that aren't a new list item
      const extraLines = [];
      while (i < lines.length && lines[i].trim() !== "") {
        const nextList = lines[i].match(/^(\s*)([-*+]|\d+\.)\s+/);
        if (nextList) break;
        const leadSpaces = (lines[i].match(/^(\s*)/) || ["", ""])[1].length;
        if (leadSpaces <= baseIndent) break;
        extraLines.push(lines[i].trim());
        i++;
      }

      const fullInline = [content, ...extraLines].map(renderInline).join("<br>");
      items.push({ html: fullInline, task: isTask, checked, nested: "" });
    }

    const body = items
      .map(it => {
        if (it.task) {
          return `<li class="md-task"><input type="checkbox" disabled${it.checked ? " checked" : ""} aria-label="Task item"><span>${it.html}</span>${it.nested}</li>`;
        }
        return `<li>${it.html}${it.nested}</li>`;
      })
      .join("");

    return { html: `<${tag}>${body}</${tag}>`, nextIndex: i };
  }

  function renderMarkdown(source, emptyText) {
    const raw = String(source ?? "");
    if (!raw.trim()) {
      const fallback = emptyText === undefined ? "—" : String(emptyText);
      return `<p class="md-empty">${escapeHtml(fallback)}</p>`;
    }
    const lines = stripHtmlCommentsOutsideFences(raw);
    const rendered = renderBlocks(lines);
    if (!rendered.trim()) {
      const fallback = emptyText === undefined ? "—" : String(emptyText);
      return `<p class="md-empty">${escapeHtml(fallback)}</p>`;
    }
    return rendered;
  }

  return {
    escapeHtml,
    sanitizeUrl,
    renderInline,
    renderMarkdown
  };
});
