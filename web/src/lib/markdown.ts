// Minimal SAFE markdown: everything is HTML-escaped first, then formatted.
const esc = (s: string) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!)

function inline(s: string) {
  return s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
}

const LIST = /^\s*([-*]|\d+\.)\s+/
const ROW = /^\s*\|.*\|\s*$/

export function markdown(src: string): string {
  const lines = esc(src || "").split(/\r?\n/)
  const out: string[] = []
  let i = 0
  while (i < lines.length) {
    const l = lines[i]
    if (/^```/.test(l)) {
      const buf: string[] = []
      i++
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++])
      i++
      out.push(`<pre><code>${buf.join("\n")}</code></pre>`)
      continue
    }
    const h = l.match(/^(#{1,4})\s+(.*)$/)
    if (h) {
      out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`)
      i++
      continue
    }
    if (ROW.test(l)) {
      const rows: string[] = []
      while (i < lines.length && ROW.test(lines[i])) rows.push(lines[i++])
      const cells = (r: string) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim())
      const isSep = (r: string) => /^\s*\|?[\s:\-|]+\|?\s*$/.test(r)
      let html = "<table>"
      if (rows.length > 1 && isSep(rows[1])) {
        html += "<thead><tr>" + cells(rows[0]).map((c) => `<th>${inline(c)}</th>`).join("") + "</tr></thead>"
        rows.splice(0, 2)
      }
      html += "<tbody>" + rows.map((r) => "<tr>" + cells(r).map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table>"
      out.push(html)
      continue
    }
    if (LIST.test(l)) {
      const ordered = /^\s*\d+\./.test(l)
      const items: string[] = []
      while (i < lines.length && LIST.test(lines[i])) items.push(lines[i++].replace(LIST, ""))
      const t = ordered ? "ol" : "ul"
      out.push(`<${t}>` + items.map((x) => `<li>${inline(x)}</li>`).join("") + `</${t}>`)
      continue
    }
    if (!l.trim()) {
      i++
      continue
    }
    const para: string[] = []
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|\s*\||\s*([-*]|\d+\.)\s+)/.test(lines[i])) para.push(lines[i++])
    if (!para.length) para.push(lines[i++])
    out.push(`<p>${inline(para.join("<br>"))}</p>`)
  }
  return out.join("")
}
