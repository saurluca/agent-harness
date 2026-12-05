import { Cpu } from "lucide-react"
import { useStore } from "@/lib/store"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

const price = (v?: number | null) => (v == null ? "?" : `$${v}`)

/** Model for the next run. The list comes from models.yaml via /api/models. */
export function ModelPicker() {
  const { models, model, setModel, modelLabel } = useStore()
  if (!models || !models.models.length) return null
  return (
    <Select value={model} onValueChange={setModel}>
      <SelectTrigger
        size="sm"
        aria-label="Model"
        title={models.live ? "Model for this run" : "Test mode: no API key set, runs use no model"}
        className="h-6 gap-1 border-transparent bg-white/[0.04] px-2 text-[11.5px] text-zinc-400 hover:text-zinc-200"
      >
        <Cpu className="size-3" />
        <SelectValue>{modelLabel(model)}</SelectValue>
      </SelectTrigger>
      <SelectContent align="start">
        {models.models.map((m) => (
          <SelectItem key={m.id} value={m.id} className="text-[12.5px]">
            <span>{m.label}</span>
            <span className="ml-3 text-[11px] text-zinc-500">
              {m.id === models.default ? "default · " : m.tier ? `${m.tier} · ` : ""}
              {price(m.price_in)} / {price(m.price_out)} per 1M
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
