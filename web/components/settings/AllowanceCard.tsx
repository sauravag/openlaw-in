import type { ModelAccess } from '@/lib/modelAccess'
import type { SettingsStrings } from '@/lib/settingsStrings'

interface AllowanceCardProps {
  access: ModelAccess
  strings: SettingsStrings
}

/** Free questions left, as a sentence and a bar a screen reader can read. */
export default function AllowanceCard({ access, strings }: AllowanceCardProps) {
  const { free_questions_remaining: remaining, free_questions_total: total } = access
  const percent = total > 0 ? Math.round((remaining / total) * 100) : 0
  return (
    <section aria-labelledby="allowance-title" className="flex flex-col gap-3 rounded-xl border border-line p-5">
      <h2 id="allowance-title" className="text-lg font-semibold text-ink">
        {strings.allowanceTitle}
      </h2>
      <p className="text-base text-ink tabular-nums">
        {remaining > 0 ? strings.allowanceUsage(remaining, total) : strings.allowanceSpent}
      </p>
      <div
        role="progressbar"
        aria-label={strings.allowanceTitle}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={remaining}
        className="h-2 w-full overflow-hidden rounded-full bg-tint"
      >
        <div className="h-full rounded-full bg-brand" style={{ width: `${percent}%` }} />
      </div>
      <p className="text-sm text-muted">{strings.allowanceExplainer}</p>
    </section>
  )
}
