import { Check } from "lucide-react"
import { cn } from "@/lib/utils"
import { STEPS, type RunView } from "@/lib/derive"

export function Stepper({ d }: { d: RunView }) {
  const finished = d.status === "done" || d.status === "escalated" || (!!d.result && d.status !== "failed" && !d.open.length)
  return (
    <ol className="flex items-center gap-2">
      {STEPS.map((s, i) => {
        const done = finished ? i <= Math.max(d.maxIdx, 4) : i < d.stepIdx
        const current = !finished && i === d.stepIdx
        const error = current && d.status === "failed"
        const waiting = current && d.open.length > 0
        return (
          <li key={s.label} className="flex flex-1 items-center gap-2">
            <span
              className={cn(
                "grid size-4 shrink-0 place-items-center rounded-full border text-[9px]",
                done && "border-transparent bg-white/[0.1] text-zinc-300",
                current && !error && !waiting && "border-brand text-brand",
                waiting && "border-warn text-warn",
                error && "border-bad text-bad",
                !done && !current && "border-white/15"
              )}
            >
              {done ? <Check className="size-2.5" strokeWidth={3} /> : current ? <span className={cn("size-1.5 rounded-full", error ? "bg-bad" : waiting ? "bg-warn" : "bg-brand")} /> : null}
            </span>
            <span className={cn("text-[12px]", done ? "text-zinc-400" : current ? "text-zinc-100" : "text-zinc-600")}>{s.label}</span>
            {i < STEPS.length - 1 && <span className={cn("h-px flex-1", done ? "bg-white/15" : "bg-white/[0.06]")} />}
          </li>
        )
      })}
    </ol>
  )
}
