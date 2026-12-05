import { useEffect, useMemo } from "react"
import { ShieldAlert, TriangleAlert, CircleX, Info, PanelRight } from "lucide-react"
import { useRun } from "@/hooks/useRun"
import { deriveRun, displayStatus, statusLabel } from "@/lib/derive"
import { useStore } from "@/lib/store"
import { relTime, absTime } from "@/lib/format"
import { Chip, IconButton, Mono, StatusDot, Surface } from "./bits"
import { Stepper } from "./Stepper"
import { ActivityFeed } from "./ActivityFeed"
import { Conversation } from "./Conversation"
import { cn } from "@/lib/utils"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"

function Notice({ tone, icon, children }: { tone: "bad" | "warn" | "info"; icon: React.ReactNode; children: React.ReactNode }) {
  const c = tone === "bad" ? "text-[#ff9b9e]" : tone === "warn" ? "text-warn" : "text-zinc-400"
  return (
    <div className="flex items-start gap-2.5 rounded-lg border border-border bg-white/[0.02] px-3 py-2 text-[12.5px] leading-relaxed text-zinc-300">
      <span className={`mt-0.5 ${c} [&_svg]:size-3.5`}>{icon}</span>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

export function RunView({ runId, focus }: { runId: string; focus?: string }) {
  const { usecases, setVerify, refreshRuns, refreshInbox, rightOpen, toggleRight } = useStore()
  const { state, events, verify, refreshState } = useRun(runId, () => {
    refreshRuns()
    refreshInbox()
  })
  const d = useMemo(() => deriveRun(events, state), [events, state])
  useEffect(() => setVerify(verify), [verify, setVerify])
  useEffect(() => () => setVerify(null), [setVerify])

  const st = state || {}
  const started = events.find((e) => e.type === "run.started")
  const question: string = st.question || started?.data?.question || ""
  const uc = usecases.find((u) => u.id === (st.usecase || started?.data?.usecase))
  const createdAt = st.created_at || started?.at
  const sc = d.scope
  const security = d.alerts.filter((a) => !a.data?.out_of_scope)

  const status = displayStatus(d)

  const header = (
    <>
      <div className="flex min-w-0 items-center gap-2 text-[12px] text-zinc-500">
        <Mono className="text-zinc-500">{runId}</Mono>
        {uc && (
          <>
            <span className="text-zinc-700">·</span>
            <span className="truncate">{uc.title}</span>
          </>
        )}
        {sc?.title && (
          <Tooltip>
            <TooltipTrigger asChild>
              <span className="ml-1">
                <Chip>
                  <span className="size-1.5 rounded-full bg-brand" />
                  {sc.title}
                  {sc.extended?.length ? <span className="text-warn">+{sc.extended.length}</span> : null}
                </Chip>
              </span>
            </TooltipTrigger>
            <TooltipContent>
              Hard data scope, enforced by the proxy. Tables: {(sc.tables || []).join(", ")}
              {sc.extended?.length ? ` · allowed once: ${sc.extended.join(", ")}` : ""}
              {sc.selected_by ? ` · selected by ${sc.selected_by}` : ""}
            </TooltipContent>
          </Tooltip>
        )}
      </div>

      <h1 className="mt-3 text-[22px] leading-snug font-semibold tracking-[-0.015em] text-zinc-50">{question || "…"}</h1>
      <p className="mt-1.5 text-[12.5px] text-zinc-500">
        Asked by <span className="text-zinc-400">{st.user || started?.data?.user || "–"}</span>
        {createdAt && (
          <span title={absTime(createdAt)}> · {relTime(createdAt)}</span>
        )}
        {uc && <> · {uc.department}</>}
        {d.interpretation && d.interpretation !== question && <> · understood as “{d.interpretation}”</>}
      </p>

      <div className="mt-7">
        <Stepper d={d} />
      </div>

      {(d.failure || st.status_note || d.status === "escalated" || security.length > 0) && (
        <div className="mt-6 space-y-2">
          {d.failure && <Notice tone="bad" icon={<CircleX />}>{d.failure.summary}</Notice>}
          {st.status_note && <Notice tone="info" icon={<Info />}>{st.status_note}</Notice>}
          {d.status === "escalated" && (
            <Notice tone="warn" icon={<TriangleAlert />}>Escalated: the agent handed this over to a human. See open points and checks.</Notice>
          )}
          {security.length > 0 && (
            <Notice tone="bad" icon={<ShieldAlert />}>
              {security.length} security event{security.length === 1 ? "" : "s"}: {security[security.length - 1].summary}
            </Notice>
          )}
        </div>
      )}
    </>
  )

  return (
    <>
      <Surface className={cn("flex-col transition-[margin] duration-150", rightOpen && "mr-0")}>
        <div className="flex h-11 shrink-0 items-center gap-2 px-3">
          <span className="ml-auto flex items-center gap-1.5 pr-1 text-[12px] text-zinc-400">
            <StatusDot status={status} />
            {statusLabel(status)}
          </span>
          {!rightOpen && (
            <IconButton label="Show activity" hint="]" onClick={toggleRight}>
              <PanelRight />
            </IconButton>
          )}
        </div>
        <Conversation runId={runId} d={d} events={events} question={question} focus={focus} onAnswered={refreshState} header={header} />
      </Surface>
      <aside
        className={cn(
          "h-full shrink-0 overflow-hidden bg-sidebar transition-[width] duration-150 ease-out",
          rightOpen ? "w-[340px]" : "w-0"
        )}
        aria-hidden={!rightOpen}
      >
        <ActivityFeed runId={runId} events={events} verify={verify} onClose={toggleRight} />
      </aside>
    </>
  )
}
