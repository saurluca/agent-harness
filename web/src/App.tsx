import { useEffect } from "react"
import { StoreProvider, useStore } from "@/lib/store"
import { Sidebar } from "@/components/Sidebar"
import { RunView } from "@/components/RunView"
import { NewRunView } from "@/components/NewRunView"
import { InboxView } from "@/components/InboxView"
import { KnowledgeView } from "@/components/KnowledgeView"
import { CommandMenu } from "@/components/CommandMenu"
import { Surface } from "@/components/bits"
import { Toaster } from "@/components/ui/sonner"
import { TooltipProvider } from "@/components/ui/tooltip"

function Shortcuts() {
  const { setCommandOpen, route, toggleLeft, toggleRight } = useStore()
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const el = document.activeElement as HTMLElement | null
      const typing = !!el && (/INPUT|TEXTAREA|SELECT/.test(el.tagName) || el.isContentEditable)
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault()
        setCommandOpen(true)
      } else if (e.key === "/" && !typing) {
        const target = document.getElementById(route.view === "run" ? "agent-reply" : "new-run-input") as HTMLTextAreaElement | null
        if (target && !target.disabled) {
          e.preventDefault()
          target.focus()
        }
      } else if ((e.key === "[" || e.key === "]") && !typing && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault()
        if (e.key === "[") toggleLeft()
        else toggleRight()
      } else if (e.key === "Escape" && typing) {
        el?.blur()
      }
    }
    window.addEventListener("keydown", on)
    return () => window.removeEventListener("keydown", on)
  }, [setCommandOpen, route.view, toggleLeft, toggleRight])
  return null
}

function Main() {
  const { route } = useStore()
  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar />
      {route.view === "run" ? (
        <RunView key={route.id} runId={route.id} focus={route.focus} />
      ) : (
        <Surface>{route.view === "inbox" ? <InboxView /> : route.view === "knowledge" ? <KnowledgeView /> : <NewRunView />}</Surface>
      )}
      <CommandMenu />
      <Shortcuts />
    </div>
  )
}

export default function App() {
  return (
    <StoreProvider>
      <TooltipProvider>
        <Main />
        <Toaster position="bottom-right" />
      </TooltipProvider>
    </StoreProvider>
  )
}
