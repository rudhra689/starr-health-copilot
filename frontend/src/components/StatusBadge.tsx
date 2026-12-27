import React from 'react'

export function DecisionBadge({ decision }: { decision: string | null | undefined }) {
  if (!decision) return <span className="text-slate-400 text-xs">—</span>
  const map: Record<string, string> = {
    approve: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    partial: 'bg-amber-50 text-amber-800 border-amber-200',
    reject: 'bg-rose-50 text-rose-700 border-rose-200',
    query: 'bg-violet-50 text-violet-700 border-violet-200',
  }
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold border capitalize ${
        map[decision] || 'bg-slate-100 text-slate-700 border-slate-200'
      }`}
    >
      {decision}
    </span>
  )
}

export function StatusBadge({ status }: { status: string | null | undefined }) {
  const map: Record<string, string> = {
    queued: 'bg-slate-100 text-slate-700 border-slate-200',
    processing: 'bg-sky-50 text-sky-700 border-sky-200',
    ready: 'bg-teal-50 text-teal-700 border-teal-200',
    failed: 'bg-rose-50 text-rose-700 border-rose-200',
    synced: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    pending: 'bg-slate-100 text-slate-600 border-slate-200',
  }
  const s = status || 'unknown'
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium border capitalize ${
        map[s] || 'bg-slate-100 text-slate-700 border-slate-200'
      }`}
    >
      {s === 'processing' && (
        <span className="w-1.5 h-1.5 rounded-full bg-sky-500 animate-pulse mr-1.5" />
      )}
      {s}
    </span>
  )
}

export function ClaimTypeBadge({ claimType }: { claimType: string | null | undefined }) {
  if (!claimType) return <span className="text-slate-400 text-xs">—</span>
  const isDaycare = claimType === 'daycare'
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold border ${
        isDaycare
          ? 'bg-cyan-50 text-cyan-800 border-cyan-200'
          : 'bg-slate-100 text-slate-700 border-slate-200'
      }`}
    >
      {isDaycare ? 'Day-care' : 'Inpatient'}
    </span>
  )
}

export function FraudBadge({ flags }: { flags: string[] }) {
  if (!flags || flags.length === 0) {
    return <span className="text-xs text-slate-400">Clean</span>
  }
  return (
    <div className="flex flex-wrap gap-1">
      {flags.map((f) => (
        <span
          key={f}
          className="inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-medium bg-rose-50 text-rose-700 border border-rose-200"
        >
          {f}
        </span>
      ))}
    </div>
  )
}
