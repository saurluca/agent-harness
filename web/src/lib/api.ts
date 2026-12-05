import { toast } from "sonner"

export class ApiError extends Error {}

/** fetch + JSON with readable errors. Errors are also shown as a toast unless quiet. */
export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; quiet?: boolean } = {}): Promise<T> {
  try {
    const res = await fetch(path, {
      method: opts.method ?? (opts.body ? "POST" : "GET"),
      headers: { "Content-Type": "application/json" },
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    })
    const text = await res.text()
    let data: any
    try {
      data = text ? JSON.parse(text) : null
    } catch {
      data = text
    }
    if (!res.ok) {
      let d = data && data.detail !== undefined ? data.detail : data
      if (typeof d !== "string") d = JSON.stringify(d)
      throw new ApiError(`${res.status} · ${d}`)
    }
    return data as T
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e)
    if (!opts.quiet) toast.error(msg.startsWith("Failed to fetch") ? "API unreachable" : msg)
    throw e
  }
}

export const enc = encodeURIComponent
