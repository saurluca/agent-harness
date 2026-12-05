import { useState } from "react"
import { BookOpen, Check, ChevronsUpDown, Inbox, Search, SquarePen, UserRound } from "lucide-react"
import { useStore } from "@/lib/store"
import { cn } from "@/lib/utils"
import { relTime } from "@/lib/format"
import { StatusDot } from "./bits"
import { Input } from "@/components/ui/input"
import { ScrollArea } from "@/components/ui/scroll-area"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

function Logo() {
  return (
    <span className="grid size-5 place-items-center rounded-[5px] bg-white/90 text-zinc-950">
      <svg viewBox="0 0 16 16" className="size-3" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
        <path d="M4 3v10M12 3v10M4 8h8" />
      </svg>
    </span>
  )
}

function NavItem({ active, icon, label, onClick, right }: { active?: boolean; icon: React.ReactNode; label: string; onClick: () => void; right?: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        "flex h-7 w-full items-center gap-2 rounded-md px-2 text-[13px] text-zinc-400 transition-colors hover:bg-white/[0.04] hover:text-zinc-200 [&_svg]:size-[15px]",
        active && "bg-white/[0.06] text-zinc-100"
      )}
    >
      {icon}
      <span className="flex-1 truncate text-left">{label}</span>
      {right}
    </button>
  )
}

export function Sidebar() {
  const { route, go, usecases, uc, setUc, user, setUser, knownUsers, runs, inbox, health, verify, setCommandOpen } = useStore()
  const [customUser, setCustomUser] = useState("")
  const ucTitle = (id?: string) => usecases.find((u) => u.id === id)?.title
  const offline = health?.llm.mode === "offline"

  return (
    <aside className="flex h-full w-[232px] shrink-0 flex-col bg-sidebar">
      <div className="flex h-12 items-center gap-2 px-4">
        <Logo />
        <span className="text-[13px] font-semibold tracking-tight text-zinc-100">Agent Harness</span>
        <button
          onClick={() => setCommandOpen(true)}
          className="ml-auto grid size-6 place-items-center rounded-md text-zinc-500 hover:bg-white/[0.05] hover:text-zinc-300"
          aria-label="Search"
        >
          <Search className="size-3.5" />
        </button>
      </div>

      <div className="px-2.5">
        <DropdownMenu>
          <DropdownMenuTrigger className="flex w-full items-center gap-2 rounded-md border border-border px-2.5 py-1.5 text-left outline-none hover:bg-white/[0.03] data-[state=open]:bg-white/[0.04]">
            <div className="min-w-0 flex-1">
              <div className="truncate text-[12.5px] font-medium text-zinc-200">{uc?.title || "No use case"}</div>
              <div className="truncate text-[11px] text-muted-foreground">{uc?.department || "Configure usecases/*.yaml"}</div>
            </div>
            <ChevronsUpDown className="size-3.5 shrink-0 text-zinc-500" />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-[300px]">
            <DropdownMenuLabel>Use case</DropdownMenuLabel>
            {usecases.map((u) => (
              <DropdownMenuItem key={u.id} onSelect={() => setUc(u.id)} className="items-start">
                <div className="min-w-0 flex-1">
                  <div className="truncate">{u.title}</div>
                  <div className="truncate text-[11px] text-muted-foreground">{u.department}</div>
                </div>
                {u.id === uc?.id && <Check className="mt-0.5 size-3.5" />}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <nav className="mt-3 space-y-px px-2.5">
        <NavItem active={route.view === "new"} icon={<SquarePen />} label="New run" onClick={() => go({ view: "new" })} />
        <NavItem
          active={route.view === "inbox"}
          icon={<Inbox />}
          label="Inbox"
          onClick={() => go({ view: "inbox" })}
          right={inbox.length ? <span className="rounded-full bg-brand/20 px-1.5 text-[11px] font-medium leading-[18px] text-[#b4b7ff]">{inbox.length}</span> : null}
        />
        <NavItem active={route.view === "knowledge"} icon={<BookOpen />} label="Knowledge" onClick={() => go({ view: "knowledge" })} />
      </nav>

      <div className="mt-5 mb-1 flex items-center px-4 text-[11.5px] font-medium text-zinc-500">Runs</div>
      <ScrollArea className="min-h-0 flex-1 px-2.5">
        <div className="space-y-px pb-3">
          {!runs.length && <div className="px-2 py-1 text-[12px] text-zinc-600">No runs yet</div>}
          {runs.slice(0, 40).map((r) => {
            const active = route.view === "run" && route.id === r.id
            return (
              <button
                key={r.id}
                onClick={() => go({ view: "run", id: r.id })}
                title={`${r.question || r.id}\n${ucTitle(r.usecase) || r.usecase || ""} · ${relTime(r.created_at)}`}
                className={cn(
                  "flex h-7 w-full items-center gap-2.5 rounded-md px-2 text-left text-[12.5px] text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-200",
                  active && "bg-white/[0.06] text-zinc-100"
                )}
              >
                <StatusDot status={r.status} />
                <span className="truncate">{r.question || r.id}</span>
              </button>
            )
          })}
        </div>
      </ScrollArea>

      <div className="space-y-2 border-t border-border px-2.5 pt-2.5 pb-3">
        <DropdownMenu>
          <DropdownMenuTrigger className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left outline-none hover:bg-white/[0.04] data-[state=open]:bg-white/[0.05]">
            <span className="grid size-5 place-items-center rounded-full bg-white/[0.08] text-[10px] font-semibold uppercase text-zinc-300">
              {user.slice(0, 1)}
            </span>
            <span className="min-w-0 flex-1 truncate text-[12.5px] text-zinc-300">{user}</span>
            <ChevronsUpDown className="size-3.5 text-zinc-500" />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" side="top" className="w-[260px]">
            <DropdownMenuLabel>Act as user</DropdownMenuLabel>
            {knownUsers.map((u) => (
              <DropdownMenuItem key={u.id} onSelect={() => setUser(u.id)}>
                <UserRound />
                <span className="flex-1 truncate">{u.id}</span>
                <span className="text-[11px] text-muted-foreground">{u.expert ? "expert" : u.domain}</span>
                {u.id === user && <Check className="size-3.5" />}
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
            <form
              className="p-1"
              onSubmit={(e) => {
                e.preventDefault()
                if (customUser.trim()) setUser(customUser)
                setCustomUser("")
              }}
            >
              <Input
                value={customUser}
                onChange={(e) => setCustomUser(e.target.value)}
                onKeyDown={(e) => e.stopPropagation()}
                placeholder="Other user id…"
                className="h-7 text-xs"
              />
            </form>
          </DropdownMenuContent>
        </DropdownMenu>
        <div className="flex items-center gap-4 px-2 text-[11px] whitespace-nowrap text-zinc-500">
          <Tooltip>
            <TooltipTrigger asChild>
              <span className="flex min-w-0 items-center gap-1.5">
                <span className={cn("size-1.5 rounded-full", !health ? "bg-bad" : offline ? "bg-warn" : "bg-ok")} />
                <span className="truncate">{!health ? "API offline" : offline ? "Offline mode" : health.llm.mode}</span>
              </span>
            </TooltipTrigger>
            <TooltipContent side="top">{health ? `LLM: ${health.llm.model || health.llm.mode}` : "The API is not reachable"}</TooltipContent>
          </Tooltip>
          {verify && (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="flex items-center gap-1.5">
                  <span className={cn("size-1.5 rounded-full", verify.ok ? "bg-ok" : "bg-bad")} />
                  {verify.ok ? "Log intact" : "Log tampered"}
                </span>
              </TooltipTrigger>
              <TooltipContent side="top">{verify.ok ? `${verify.count} records, hash chain verified` : verify.message}</TooltipContent>
            </Tooltip>
          )}
        </div>
      </div>
    </aside>
  )
}
