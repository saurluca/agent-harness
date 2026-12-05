import type { ReactNode } from "react"
import { CircleCheck, CircleDashed, CircleMinus, CircleX, TriangleAlert } from "lucide-react"
import { cn } from "@/lib/utils"
import { statusTone } from "@/lib/derive"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"

const TONE: Record<string, string> = {
  running: "bg-brand",
  waiting: "bg-warn",
  expert: "bg-warn/60 ring-1 ring-warn/70",
  done: "bg-ok",
  escalated: "bg-warn",
  failed: "bg-bad",
  idle: "bg-zinc-600",
}

export function StatusDot({ status, className }: { status?: string; className?: string }) {
  const tone = statusTone(status)
  return (
    <span className={cn("relative inline-flex size-2 shrink-0 rounded-full", TONE[tone], className)}>
      {tone === "running" && <span className="absolute inset-0 animate-ping rounded-full bg-brand/60" />}
    </span>
  )
}

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        "inline-flex h-[18px] min-w-[18px] items-center justify-center rounded border border-white/10 bg-white/[0.04] px-1 font-sans text-[10.5px] font-medium text-muted-foreground",
        className
      )}
    >
      {children}
    </kbd>
  )
}

export function SectionLabel({ children, right, className }: { children: ReactNode; right?: ReactNode; className?: string }) {
  return (
    <div className={cn("mb-3 flex items-center justify-between gap-3", className)}>
      <h2 className="text-[12px] font-medium text-muted-foreground">{children}</h2>
      {right}
    </div>
  )
}

export function CheckIcon({ status, className }: { status: string; className?: string }) {
  const cls = cn("size-3.5 shrink-0", className)
  if (status === "pass") return <CircleCheck className={cn(cls, "text-ok")} />
  if (status === "warn") return <TriangleAlert className={cn(cls, "text-warn")} />
  if (status === "fail") return <CircleX className={cn(cls, "text-bad")} />
  if (status === "skipped") return <CircleMinus className={cn(cls, "text-muted-foreground")} />
  return <CircleDashed className={cn(cls, "text-muted-foreground")} />
}

export function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cn("font-mono text-[11.5px]", className)}>{children}</span>
}

export function Chip({ children, className, title }: { children: ReactNode; className?: string; title?: string }) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex max-w-full items-center gap-1 truncate rounded-md border border-border bg-white/[0.03] px-1.5 py-px text-[11.5px] text-muted-foreground",
        className
      )}
    >
      {children}
    </span>
  )
}

export function Pre({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <pre
      className={cn(
        "max-h-72 overflow-auto rounded-md border border-border bg-black/30 p-2.5 font-mono text-[11px] leading-relaxed text-zinc-400",
        className
      )}
    >
      {children}
    </pre>
  )
}

/** The main content panel between the sidebars. */
export function Surface({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <main className={cn("my-2 mr-2 flex min-w-0 flex-1 overflow-hidden rounded-lg border border-border bg-surface", className)}>
      {children}
    </main>
  )
}

/** Small square icon button with a tooltip (used for panel toggles and the collapsed rail). */
export function IconButton({
  label, hint, onClick, children, className, side = "bottom",
}: {
  label: string
  hint?: string
  onClick: () => void
  children: ReactNode
  className?: string
  side?: "top" | "right" | "bottom" | "left"
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={onClick}
          aria-label={label}
          className={cn(
            "relative grid size-6 shrink-0 place-items-center rounded-md text-zinc-500 transition-colors hover:bg-white/[0.05] hover:text-zinc-300 [&_svg]:size-3.5",
            className
          )}
        >
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent side={side} className="flex items-center gap-2">
        {label}
        {hint && <Kbd>{hint}</Kbd>}
      </TooltipContent>
    </Tooltip>
  )
}
