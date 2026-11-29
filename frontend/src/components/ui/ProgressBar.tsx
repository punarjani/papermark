/** Stacked progress: submitted (green) and in progress (amber) out of total. */
export function ProgressBar({
  total,
  submitted,
  inProgress,
  label,
}: {
  total: number
  submitted: number
  inProgress: number
  label: string
}) {
  const pct = (n: number) => (total > 0 ? (n / total) * 100 : 0)
  return (
    <div>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={submitted}
        className="flex h-2 w-full overflow-hidden rounded-full bg-slate-200"
      >
        <div className="bg-emerald-500" style={{ width: `${pct(submitted)}%` }} />
        <div className="bg-amber-400" style={{ width: `${pct(inProgress)}%` }} />
      </div>
      <p className="mt-1 text-xs text-slate-500">
        {submitted} of {total} submitted{inProgress > 0 && ` · ${inProgress} in progress`}
      </p>
    </div>
  )
}
