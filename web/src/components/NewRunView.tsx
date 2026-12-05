import { useEffect, useRef, useState } from "react"
import { ArrowUp, CornerDownRight } from "lucide-react"
import { useStore } from "@/lib/store"
import { api } from "@/lib/api"
import { Kbd } from "./bits"
import { ModelPicker } from "./ModelPicker"
import { Button } from "@/components/ui/button"
import { ScrollArea } from "@/components/ui/scroll-area"

export function NewRunView() {
  const { uc, user, go, refreshRuns, model } = useStore()
  const [q, setQ] = useState("")
  const [busy, setBusy] = useState(false)
  const ref = useRef<HTMLTextAreaElement>(null)
  useEffect(() => ref.current?.focus(), [uc?.id])

  const start = async () => {
    if (!uc || !q.trim() || busy) return
    setBusy(true)
    try {
      const r = await api<{ run_id: string }>("/api/runs", { body: { usecase: uc.id, question: q.trim(), user, model: model || undefined } })
      setQ("")
      refreshRuns()
      go({ view: "run", id: r.run_id })
    } catch {
      /* toast */
    } finally {
      setBusy(false)
    }
  }

  const examples = uc?.example_questions || []
  return (
    <ScrollArea className="h-full flex-1">
      <div className="mx-auto flex min-h-full max-w-[640px] flex-col px-8 pt-[14vh] pb-16">
        <div className="text-[12px] text-zinc-500">
          {uc ? (
            <>
              {uc.title} <span className="text-zinc-700">·</span> {uc.department}
            </>
          ) : (
            "No use case configured"
          )}
        </div>
        <h1 className="mt-2 text-[22px] font-semibold tracking-[-0.015em] text-zinc-50">What should the agent do?</h1>
        {uc?.description && <p className="mt-1.5 line-clamp-2 text-[13px] leading-relaxed text-zinc-500">{uc.description}</p>}

        <div className="mt-6 rounded-xl border border-white/[0.09] bg-white/[0.02] transition-colors focus-within:border-white/[0.18]">
          <textarea
            id="new-run-input"
            ref={ref}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault()
                start()
              }
            }}
            rows={4}
            placeholder="Ask a question or describe a task in plain language…"
            className="block w-full resize-none bg-transparent px-4 pt-3.5 text-[14px] leading-relaxed text-zinc-100 outline-none placeholder:text-zinc-600"
          />
          <div className="flex items-center justify-between px-3 pb-3">
            <div className="flex items-center gap-2">
              <ModelPicker />
              <span className="flex items-center gap-1.5 text-[11.5px] text-zinc-600">
                as <span className="text-zinc-400">{user}</span>
              </span>
            </div>
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1 text-[11.5px] text-zinc-600">
                <Kbd>⌘</Kbd>
                <Kbd>↵</Kbd>
              </span>
              <Button size="sm" disabled={!uc || !q.trim() || busy} onClick={start}>
                <ArrowUp />
                Start run
              </Button>
            </div>
          </div>
        </div>

        {examples.length > 0 && (
          <div className="mt-8">
            <div className="mb-1.5 px-2 text-[11.5px] font-medium text-zinc-500">Examples</div>
            <div className="space-y-px">
              {examples.slice(0, 7).map((e) => (
                <button
                  key={e}
                  onClick={() => {
                    setQ(e)
                    ref.current?.focus()
                  }}
                  className="group flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-[13px] text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100"
                >
                  <CornerDownRight className="size-3.5 shrink-0 text-zinc-600 group-hover:text-zinc-400" />
                  <span className="truncate">{e}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </ScrollArea>
  )
}
