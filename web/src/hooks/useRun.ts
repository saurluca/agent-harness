import { useCallback, useEffect, useRef, useState } from "react"
import { api, enc } from "@/lib/api"
import type { HarnessEvent, Json, Verify } from "@/lib/types"

/** Loads a run's state and follows its audit-log events over SSE. */
export function useRun(runId: string | null, onActivity?: () => void) {
  const [state, setState] = useState<Json | null>(null)
  const [events, setEvents] = useState<HarnessEvent[]>([])
  const [verify, setVerify] = useState<Verify | null>(null)
  const verifyTimer = useRef<number | undefined>(undefined)
  const activity = useRef(onActivity)
  activity.current = onActivity

  const refreshState = useCallback(async () => {
    if (!runId) return
    try {
      setState(await api(`/api/runs/${enc(runId)}`, { quiet: true }))
    } catch {
      /* the event stream still shows what happened */
    }
  }, [runId])

  const runVerify = useCallback(async () => {
    if (!runId) return
    try {
      setVerify(await api<Verify>(`/api/runs/${enc(runId)}/log/verify`, { quiet: true }))
    } catch (e) {
      setVerify({ ok: false, message: e instanceof Error ? e.message : String(e), count: null })
    }
  }, [runId])

  useEffect(() => {
    setState(null)
    setEvents([])
    setVerify(null)
    if (!runId) return
    let closed = false
    api(`/api/runs/${enc(runId)}`)
      .then((s) => !closed && setState(s))
      .catch(() => {})
    const es = new EventSource(`/api/runs/${enc(runId)}/events`)
    const scheduleVerify = (ms = 700) => {
      window.clearTimeout(verifyTimer.current)
      verifyTimer.current = window.setTimeout(runVerify, ms)
    }
    let stateTimer: number | undefined
    es.addEventListener("harness", (m) => {
      const ev = JSON.parse((m as MessageEvent).data) as HarnessEvent
      setEvents((prev) => (prev.length && ev.seq <= prev[prev.length - 1].seq ? prev : [...prev, ev]))
      scheduleVerify()
      if (["decision.requested", "decision.received", "result", "run.finished", "run.failed", "run.status"].includes(ev.type)) {
        window.clearTimeout(stateTimer)
        stateTimer = window.setTimeout(refreshState, 250)
        activity.current?.()
      }
    })
    es.addEventListener("end", () => {
      es.close()
      refreshState()
      scheduleVerify(100)
      activity.current?.()
    })
    return () => {
      closed = true
      es.close()
      window.clearTimeout(verifyTimer.current)
      window.clearTimeout(stateTimer)
    }
  }, [runId, refreshState, runVerify])

  return { state, events, verify, refreshState }
}
