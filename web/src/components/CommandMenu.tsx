import { BookOpen, Check, Inbox, Layers, SquarePen } from "lucide-react"
import { useStore } from "@/lib/store"
import { StatusDot } from "./bits"
import { CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"

export function CommandMenu() {
  const { commandOpen, setCommandOpen, usecases, uc, setUc, runs, go } = useStore()
  const run = (fn: () => void) => {
    fn()
    setCommandOpen(false)
  }
  return (
    <CommandDialog open={commandOpen} onOpenChange={setCommandOpen} title="Command menu" description="Switch use case, jump to a run or start a new one">
      <CommandInput placeholder="Type a command or search…" />
      <CommandList>
        <CommandEmpty>No results.</CommandEmpty>
        <CommandGroup heading="Actions">
          <CommandItem onSelect={() => run(() => go({ view: "new" }))}>
            <SquarePen />
            New run
          </CommandItem>
          <CommandItem onSelect={() => run(() => go({ view: "inbox" }))}>
            <Inbox />
            Inbox
          </CommandItem>
          <CommandItem onSelect={() => run(() => go({ view: "knowledge" }))}>
            <BookOpen />
            Knowledge
          </CommandItem>
        </CommandGroup>
        <CommandGroup heading="Use case">
          {usecases.map((u) => (
            <CommandItem key={u.id} value={`usecase ${u.title} ${u.department}`} onSelect={() => run(() => setUc(u.id))}>
              <Layers />
              <span className="truncate">{u.title}</span>
              <span className="ml-auto flex items-center gap-2 text-[11.5px] text-muted-foreground">
                {u.department}
                {u.id === uc?.id && <Check className="size-3.5" />}
              </span>
            </CommandItem>
          ))}
        </CommandGroup>
        <CommandGroup heading="Runs">
          {runs.slice(0, 30).map((r) => (
            <CommandItem key={r.id} value={`run ${r.id} ${r.question}`} onSelect={() => run(() => go({ view: "run", id: r.id }))}>
              <StatusDot status={r.status} className="mx-1" />
              <span className="truncate">{r.question || r.id}</span>
            </CommandItem>
          ))}
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  )
}
