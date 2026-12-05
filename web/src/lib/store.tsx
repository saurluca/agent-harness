import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react"
import { api, enc } from "./api"
import type { DecisionRequest, Health, ModelList, RunSummary, UseCase, Verify } from "./types"

export type Route =
  | { view: "new" }
  | { view: "run"; id: string; focus?: string }
  | { view: "inbox" }
  | { view: "knowledge" }

function parseHash(): Route {
  const h = window.location.hash
  const legacy = h.match(/run=([\w.-]+)/)
  if (legacy) return { view: "run", id: legacy[1] }
  const m = h.match(/^#\/run\/([\w.-]+)(?:\?focus=([\w.-]+))?/)
  if (m) return { view: "run", id: m[1], focus: m[2] }
  if (h.startsWith("#/inbox")) return { view: "inbox" }
  if (h.startsWith("#/knowledge")) return { view: "knowledge" }
  return { view: "new" }
}

function toHash(r: Route) {
  if (r.view === "run") return `#/run/${r.id}${r.focus ? `?focus=${r.focus}` : ""}`
  return `#/${r.view}`
}

export interface KnownUser {
  id: string
  domain?: string
  expert?: string
}

interface Store {
  route: Route
  go: (r: Route) => void
  usecases: UseCase[]
  uc: UseCase | null
  setUc: (id: string) => void
  user: string
  setUser: (id: string) => void
  knownUsers: KnownUser[]
  runs: RunSummary[]
  refreshRuns: () => void
  inbox: DecisionRequest[]
  refreshInbox: () => void
  health: Health | null
  models: ModelList | null
  /** Model id chosen for the next run. */
  model: string
  setModel: (id: string) => void
  modelLabel: (id?: string | null) => string
  verify: Verify | null
  setVerify: (v: Verify | null) => void
  commandOpen: boolean
  setCommandOpen: (o: boolean) => void
  leftOpen: boolean
  toggleLeft: () => void
  rightOpen: boolean
  toggleRight: () => void
}

function usePanel(key: string, initial: () => boolean) {
  const [open, setOpen] = useState(initial)
  const toggle = useCallback(() => {
    setOpen((o) => {
      localStorage.setItem(key, o ? "0" : "1")
      return !o
    })
  }, [key])
  return [open, toggle] as const
}

const Ctx = createContext<Store | null>(null)

export function useStore() {
  const s = useContext(Ctx)
  if (!s) throw new Error("StoreProvider missing")
  return s
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const [route, setRoute] = useState<Route>(parseHash)
  const [usecases, setUsecases] = useState<UseCase[]>([])
  const [ucId, setUcId] = useState<string>(() => localStorage.getItem("harness.uc") || "")
  const [user, setUserState] = useState<string>(() => localStorage.getItem("harness.user") || "demo-user")
  const [runs, setRuns] = useState<RunSummary[]>([])
  const [inbox, setInbox] = useState<DecisionRequest[]>([])
  const [health, setHealth] = useState<Health | null>(null)
  const [models, setModels] = useState<ModelList | null>(null)
  const [modelChoice, setModelChoice] = useState<string>(() => localStorage.getItem("harness.model") || "")
  const [verify, setVerify] = useState<Verify | null>(null)
  const [commandOpen, setCommandOpen] = useState(false)
  const [leftOpen, toggleLeft] = usePanel("harness.left", () => localStorage.getItem("harness.left") !== "0")
  // Narrow screens start with the activity sidebar collapsed.
  const [rightOpen, toggleRight] = usePanel(
    "harness.right",
    () => window.innerWidth >= 1280 && localStorage.getItem("harness.right") !== "0"
  )

  useEffect(() => {
    const on = () => setRoute(parseHash())
    window.addEventListener("hashchange", on)
    return () => window.removeEventListener("hashchange", on)
  }, [])

  const go = useCallback((r: Route) => {
    const h = toHash(r)
    if (window.location.hash !== h) window.location.hash = h
    setRoute(r)
  }, [])

  useEffect(() => {
    api<UseCase[]>("/api/usecases")
      .then((list) => setUsecases(list || []))
      .catch(() => setUsecases([]))
    api<ModelList>("/api/models", { quiet: true })
      .then(setModels)
      .catch(() => setModels(null))
    api<Health>("/api/health", { quiet: true })
      .then(setHealth)
      .catch(() => setHealth(null))
  }, [])

  const refreshRuns = useCallback(() => {
    api<RunSummary[]>("/api/runs", { quiet: true })
      .then((r) => setRuns((r || []).map((x) => ({ ...x, id: x.id || x.run_id }))))
      .catch(() => {})
  }, [])

  const refreshInbox = useCallback(() => {
    api<DecisionRequest[]>(`/api/inbox?user=${enc(user)}`, { quiet: true })
      .then((r) => setInbox(r || []))
      .catch(() => {})
  }, [user])

  useEffect(() => {
    refreshRuns()
    const t = window.setInterval(refreshRuns, 8000)
    return () => window.clearInterval(t)
  }, [refreshRuns])

  useEffect(() => {
    refreshInbox()
    const t = window.setInterval(refreshInbox, 4000)
    return () => window.clearInterval(t)
  }, [refreshInbox])

  const uc = useMemo(() => usecases.find((u) => u.id === ucId) || usecases[0] || null, [usecases, ucId])

  const setUc = useCallback((id: string) => {
    setUcId(id)
    localStorage.setItem("harness.uc", id)
  }, [])

  const setUser = useCallback((id: string) => {
    const v = id.trim() || "demo-user"
    setUserState(v)
    localStorage.setItem("harness.user", v)
  }, [])

  const knownUsers = useMemo(() => {
    const map = new Map<string, KnownUser>()
    for (const u of usecases) {
      for (const [id, domain] of Object.entries(u.user_domains || {})) map.set(id, { ...map.get(id), id, domain })
      for (const e of u.experts || []) map.set(e.id, { ...map.get(e.id), id: e.id, domain: e.domain, expert: e.name })
    }
    if (!map.has(user)) map.set(user, { id: user })
    return [...map.values()].sort((a, b) => Number(!!a.expert) - Number(!!b.expert) || a.id.localeCompare(b.id))
  }, [usecases, user])

  // A stored choice that is no longer in models.yaml falls back to the default.
  const model = models && models.models.some((m) => m.id === modelChoice) ? modelChoice : models?.default || ""
  const setModel = useCallback((id: string) => {
    setModelChoice(id)
    localStorage.setItem("harness.model", id)
  }, [])
  const modelLabel = useCallback(
    (id?: string | null) => (id && models?.models.find((m) => m.id === id)?.label) || id || "",
    [models]
  )

  const value: Store = {
    route, go, usecases, uc, setUc, user, setUser, knownUsers, runs, refreshRuns, inbox, refreshInbox,
    health, models, model, setModel, modelLabel, verify, setVerify, commandOpen, setCommandOpen, leftOpen, toggleLeft, rightOpen, toggleRight,
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
