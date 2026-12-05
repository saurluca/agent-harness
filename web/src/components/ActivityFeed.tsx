import { useMemo, useState } from "react"
import {
  ArrowRightLeft, BookCheck, BookOpen, BookPlus, ChevronRight, CircleCheck, CircleDot, CircleHelp, CircleX, Cpu, Download,
  Flag, Gauge, GitCompareArrows, Play, Recycle, ScanSearch, ShieldAlert, ShieldCheck, ShieldX, Sparkles, UserRound, Wrench, Zap,
  ArrowUpCircle, LockOpen, Database, MessageSquare, PanelRight,
} from "lucide-react"
import type { HarnessEvent, Verify } from "@/lib/types"
import { absTime, cap, clockTime, isEmpty, pretty, relTime } from "@/lib/format"
import { cn } from "@/lib/utils"
import { CheckIcon, IconButton, Pre } from "./bits"
import { Switch } from "@/components/ui/switch"
import { ScrollArea } from "@/components/ui/scroll-area"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  "run.started": Play,
  "run.status": CircleDot,
  "run.finished": CircleCheck,
  "run.failed": CircleX,
  "agent.message": MessageSquare,
  "agent.handoff": ArrowRightLeft,
  "llm.call": Cpu,
  "tool.call": Wrench,
  "tool.result": Database,
  "tool.blocked": ShieldX,
  "injection.detected": ShieldAlert,
  "knowledge.read": BookOpen,
  "knowledge.conflict": GitCompareArrows,
  "knowledge.written": BookPlus,
  "knowledge.promoted": ArrowUpCircle,
  "knowledge.reused": Recycle,
  "decision.requested": CircleHelp,
  "decision.received": BookCheck,
  "scope.selected": ScanSearch,
  "scope.extended": LockOpen,
  "expert.routed": UserRound,
  confidence: Gauge,
  "action.executed": Zap,
  result: Flag,
}

function tone(e: HarnessEvent) {
  if (e.type === "tool.blocked" || e.type === "injection.detected" || e.type === "run.failed") return "text-bad"
  if (e.type === "knowledge.conflict" || e.type === "expert.routed") return "text-warn"
  if (e.type === "decision.requested") return "text-brand"
  if (e.type === "result" || e.type === "run.finished" || e.type === "action.executed") return "text-ok"
  return "text-zinc-500"
}

const WHY = new Set(["tool.blocked", "injection.detected", "knowledge.conflict", "expert.routed"])

function EventRow({ e, tech, now }: { e: HarnessEvent; tech: boolean; now: number }) {
  const [open, setOpen] = useState(false)
  const Icon = ICONS[e.type] || Sparkles
  const expandable = ((tech || WHY.has(e.type)) && !isEmpty(e.data)) || e.summary.length > 220
  const isTech = e.audience === "tech"
  return (
    <li className="relative pl-7">
      <span className="absolute top-[5px] left-0 grid size-[18px] place-items-center rounded-full bg-[#141417] ring-4 ring-sidebar">
        {e.type === "check.result" ? <CheckIcon status={e.data?.status} className="size-3" /> : <Icon className={cn("size-3", tone(e))} />}
      </span>
      <div
        className={cn("group flex items-start gap-3 rounded-md py-1", expandable && "cursor-pointer")}
        onClick={() => expandable && setOpen(!open)}
      >
        <div className={cn("min-w-0 flex-1 text-[12.5px] leading-[1.55]", isTech ? "text-zinc-500" : "text-zinc-300")}>
          {e.role && <span className="mr-1.5 text-zinc-500">{cap(e.role)}</span>}
          <span className={cn(e.type === "tool.blocked" || e.type === "injection.detected" ? "text-[#ff9b9e]" : "")}>
            {!open && e.summary.length > 220 ? `${e.summary.slice(0, 200).trimEnd()}…` : e.summary}
          </span>
          {expandable && (
            <ChevronRight className={cn("ml-1 inline size-3 text-zinc-600 transition-transform", open && "rotate-90")} />
          )}
        </div>
        <span className="mt-px shrink-0 text-[11.5px] tabular-nums text-zinc-600" title={absTime(e.at)}>
          {tech ? <span className="mr-2 font-mono text-zinc-700">#{e.seq}</span> : null}
          {tech ? clockTime(e.at) : relTime(e.at, now)}
        </span>
      </div>
      {open && (tech || WHY.has(e.type)) && !isEmpty(e.data) && (
        <div className="mb-2 space-y-1.5">
          <Pre>{pretty(e.data)}</Pre>
          {tech && (
            <div className="truncate font-mono text-[10.5px] text-zinc-600" title={`${e.prev_hash} → ${e.hash}`}>
              {e.type} · {(e.prev_hash || "genesis").slice(0, 16)}… → {e.hash.slice(0, 16)}…
            </div>
          )}
        </div>
      )}
    </li>
  )
}

/** Right sidebar of a run: the audit trail, with technical details, log verification and export. */
export function ActivityFeed({
  runId, events, verify, onClose,
}: {
  runId: string
  events: HarnessEvent[]
  verify: Verify | null
  onClose: () => void
}) {
  const [tech, setTech] = useState(false)
  const shown = useMemo(() => events.filter((e) => tech || e.audience !== "tech"), [events, tech])
  const now = Date.now()
  return (
    <div className="flex h-full w-[340px] shrink-0 flex-col">
      <div className="flex h-12 shrink-0 items-center gap-1 pr-2.5 pl-4">
        <span className="text-[13px] font-medium text-zinc-100">Activity</span>
        <span className="ml-auto flex items-center">
          <Tooltip>
            <TooltipTrigger asChild>
              <a
                href={`/api/runs/${encodeURIComponent(runId)}/export`}
                download
                aria-label="Export log"
                className="grid size-6 place-items-center rounded-md text-zinc-500 transition-colors hover:bg-white/[0.05] hover:text-zinc-300"
              >
                <Download className="size-3.5" />
              </a>
            </TooltipTrigger>
            <TooltipContent>Export log</TooltipContent>
          </Tooltip>
          <IconButton label="Hide activity" hint="]" onClick={onClose}>
            <PanelRight />
          </IconButton>
        </span>
      </div>
      <div className="flex shrink-0 items-center gap-3 px-4 pb-3">
        <label className="flex cursor-pointer items-center gap-2 text-[12px] text-zinc-400">
          <Switch checked={tech} onCheckedChange={setTech} />
          Technical details
        </label>
        {verify && (
          <Tooltip>
            <TooltipTrigger asChild>
              <span className={cn("ml-auto flex items-center gap-1.5 text-[12px]", verify.ok ? "text-zinc-500" : "text-bad")}>
                {verify.ok ? <ShieldCheck className="size-3.5 text-ok" /> : <ShieldX className="size-3.5" />}
                {verify.ok ? "Log verified" : "Log tampered"}
              </span>
            </TooltipTrigger>
            <TooltipContent>
              {verify.ok ? `${verify.count} records, SHA-256 hash chain intact. Last ${String(verify.last_hash || "").slice(0, 12)}…` : verify.message}
            </TooltipContent>
          </Tooltip>
        )}
      </div>
      <ScrollArea className="min-h-0 flex-1">
        <ol className="relative space-y-0.5 px-4 pb-6 before:absolute before:top-3 before:bottom-9 before:left-[24.5px] before:w-px before:bg-white/[0.06]">
          {!shown.length && <li className="pl-7 text-[12.5px] text-muted-foreground">Waiting for events…</li>}
          {shown.map((e) => (
            <EventRow key={e.seq} e={e} tech={tech} now={now} />
          ))}
        </ol>
      </ScrollArea>
    </div>
  )
}
