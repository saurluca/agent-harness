export function relTime(iso?: string | null, now = Date.now()): string {
  if (!iso) return ""
  const t = new Date(iso).getTime()
  if (!Number.isFinite(t)) return ""
  const s = Math.max(0, Math.round((now - t) / 1000))
  if (s < 45) return "just now"
  const m = Math.round(s / 60)
  if (m < 60) return `${m}m ago`
  const h = Math.round(m / 60)
  if (h < 24) return `${h}h ago`
  const d = Math.round(h / 24)
  if (d < 7) return `${d}d ago`
  return new Date(t).toLocaleDateString()
}

export function absTime(iso?: string | null): string {
  if (!iso) return ""
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

export function clockTime(iso?: string | null): string {
  if (!iso) return ""
  try {
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })
  } catch {
    return iso
  }
}

export const pretty = (o: unknown) => (typeof o === "string" ? o : JSON.stringify(o, null, 2))

export const isEmpty = (o: unknown) =>
  o == null || o === "" || (Array.isArray(o) && !o.length) || (typeof o === "object" && !Object.keys(o as object).length)

export const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round((v > 1 ? v / 100 : v) * 100)}%`)

export const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s)

export const humanize = (s: string) => cap(String(s || "").replace(/[_.]/g, " "))
