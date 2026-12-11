import type { CatalogueModel } from '@/lib/modelAccess'
import type { SettingsStrings } from '@/lib/settingsStrings'

interface ModelPickerProps {
  models: CatalogueModel[]
  selected: string
  onSelect: (id: string) => void
  strings: SettingsStrings
}

/** Price per million tokens, to the precision that distinguishes cheap models. */
export function formatPrice(perMillion: number): string {
  if (perMillion === 0) return '0'
  if (perMillion < 0.1) return perMillion.toFixed(3)
  return perMillion.toFixed(2)
}

/**
 * A radio list rather than a `<select>`: each option carries a price and up
 * to two badges, which a native select cannot show, and a fieldset of radios
 * is announced properly by screen readers.
 */
export default function ModelPicker({ models, selected, onSelect, strings }: ModelPickerProps) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 font-semibold text-ink">{strings.modelLabel}</legend>
      <p className="mb-2 text-sm text-muted">{strings.modelHelp}</p>
      <div className="flex max-h-80 flex-col gap-2 overflow-y-auto pr-1">
        {models.map((model) => (
          <label
            key={model.id}
            className={`flex cursor-pointer gap-3 rounded-lg border p-3 focus-within:ring-2 focus-within:ring-brand ${
              selected === model.id ? 'border-brand bg-brand-soft' : 'border-line'
            }`}
          >
            <input
              type="radio"
              name="model"
              value={model.id}
              checked={selected === model.id}
              onChange={() => onSelect(model.id)}
              className="mt-1 h-4 w-4 accent-brand"
            />
            <span className="flex min-w-0 flex-col gap-1">
              <span className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-ink">{model.name}</span>
                {model.is_free && (
                  <span className="rounded bg-tint px-2 py-0.5 text-xs font-semibold text-ink">
                    {strings.freeBadge}
                  </span>
                )}
                {model.verified && (
                  <span className="rounded bg-brand px-2 py-0.5 text-xs font-semibold text-white">
                    {strings.verifiedBadge}
                  </span>
                )}
              </span>
              <span className="break-all text-xs text-muted">{model.id}</span>
              {!model.is_free && (
                <span className="text-xs text-muted">
                  {strings.pricePerMillion(
                    formatPrice(model.prompt_per_million),
                    formatPrice(model.completion_per_million),
                  )}
                </span>
              )}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}
