import React, { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, RefreshCw, Search, Upload } from 'lucide-react'
import { api, formatINR } from '../api'
import { ClaimTypeBadge, DecisionBadge, FraudBadge, StatusBadge } from '../components/StatusBadge'
import type { ClaimSummary } from '../types'

interface QueuePageProps {
  initialFilters?: { status?: string; decision?: string; fraud_flag?: string; claim_type?: string }
  onSelectClaim: (claimId: string) => void
  onOpenUpload: () => void
}

export function QueuePage({ initialFilters, onSelectClaim, onOpenUpload }: QueuePageProps) {
  const [items, setItems] = useState<ClaimSummary[]>([])
  const [total, setTotal] = useState(0)
  const [pages, setPages] = useState(1)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState(initialFilters?.status || '')
  const [decision, setDecision] = useState(initialFilters?.decision || '')
  const [claimType, setClaimType] = useState(initialFilters?.claim_type || '')
  const [fraudFlag, setFraudFlag] = useState(initialFilters?.fraud_flag || '')
  const [sortBy, setSortBy] = useState('created_at')
  const [sortDir, setSortDir] = useState('desc')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.listClaims({
        search: search || undefined,
        status: statusFilter || undefined,
        decision: decision || undefined,
        claim_type: claimType || undefined,
        fraud_flag: fraudFlag || undefined,
        sort_by: sortBy,
        sort_dir: sortDir,
        page,
        page_size: 15,
      })
      setItems(res.items)
      setTotal(res.total)
      setPages(res.pages)
    } catch (err: any) {
      setError(err.message || 'Failed to load claims queue')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    const hasActive = items.some((c) => c.status === 'queued' || c.status === 'processing')
    if (hasActive) {
      const timer = setInterval(load, 4000)
      return () => clearInterval(timer)
    }
  }, [page, statusFilter, decision, claimType, fraudFlag, sortBy, sortDir])

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setPage(1)
    load()
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-navy-900">Claims Queue</h1>
          <p className="text-xs text-slate-500">{total} claim(s) matching current filters</p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={load}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
          <button
            onClick={onOpenUpload}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold"
          >
            <Upload className="w-3.5 h-3.5" />
            Upload Claim
          </button>
        </div>
      </div>

      {/* Filters Toolbar */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap gap-3 items-end">
        <form onSubmit={handleSearchSubmit} className="flex-1 min-w-[220px]">
          <label className="block text-[11px] font-semibold text-slate-500 mb-1">Search</label>
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Claim ID, patient, policy, hospital, diagnosis…"
              className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 text-xs focus:ring-2 focus:ring-teal-500 outline-none"
            />
          </div>
        </form>

        <div>
          <label className="block text-[11px] font-semibold text-slate-500 mb-1">Status</label>
          <select
            value={statusFilter}
            onChange={(e) => { setStatusFilter(e.target.value); setPage(1) }}
            className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white"
          >
            <option value="">All statuses</option>
            <option value="queued">Queued</option>
            <option value="processing">Processing</option>
            <option value="ready">Ready</option>
            <option value="failed">Failed</option>
          </select>
        </div>

        <div>
          <label className="block text-[11px] font-semibold text-slate-500 mb-1">Decision</label>
          <select
            value={decision}
            onChange={(e) => { setDecision(e.target.value); setPage(1) }}
            className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white"
          >
            <option value="">All decisions</option>
            <option value="approve">Approve</option>
            <option value="partial">Partial</option>
            <option value="reject">Reject</option>
            <option value="query">Query</option>
          </select>
        </div>

        <div>
          <label className="block text-[11px] font-semibold text-slate-500 mb-1">Claim Type</label>
          <select
            value={claimType}
            onChange={(e) => { setClaimType(e.target.value); setPage(1) }}
            className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white"
          >
            <option value="">All types</option>
            <option value="inpatient">Inpatient</option>
            <option value="daycare">Day-care</option>
          </select>
        </div>

        <div>
          <label className="block text-[11px] font-semibold text-slate-500 mb-1">Fraud Flag</label>
          <select
            value={fraudFlag}
            onChange={(e) => { setFraudFlag(e.target.value); setPage(1) }}
            className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white"
          >
            <option value="">Any / All</option>
            <option value="any">Flagged only</option>
            <option value="none">Clean only</option>
            <option value="duplicate_bill">duplicate_bill</option>
            <option value="impossible_dates">impossible_dates</option>
            <option value="total_mismatch">total_mismatch</option>
            <option value="name_age_mismatch">name_age_mismatch</option>
          </select>
        </div>

        <div>
          <label className="block text-[11px] font-semibold text-slate-500 mb-1">Sort</label>
          <select
            value={`${sortBy}:${sortDir}`}
            onChange={(e) => {
              const [sb, sd] = e.target.value.split(':')
              setSortBy(sb); setSortDir(sd); setPage(1)
            }}
            className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white"
          >
            <option value="created_at:desc">Newest first</option>
            <option value="created_at:asc">Oldest first</option>
            <option value="admission_date:desc">Admission (newest)</option>
            <option value="admission_date:asc">Admission (oldest)</option>
            <option value="payable_amount:desc">Payable (high → low)</option>
            <option value="total_billed:desc">Billed (high → low)</option>
          </select>
        </div>
      </div>

      {error && (
        <div className="bg-rose-50 border border-rose-200 rounded-xl p-3 text-xs text-rose-700">{error}</div>
      )}

      {/* Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-500 uppercase text-[10px] tracking-wider">
              <tr>
                <th className="px-4 py-3 font-semibold">Claim ID</th>
                <th className="px-4 py-3 font-semibold">Patient / Policy</th>
                <th className="px-4 py-3 font-semibold">Admission</th>
                <th className="px-4 py-3 font-semibold">Diagnosis</th>
                <th className="px-4 py-3 font-semibold">Type</th>
                <th className="px-4 py-3 font-semibold text-right">Billed</th>
                <th className="px-4 py-3 font-semibold text-right">Payable</th>
                <th className="px-4 py-3 font-semibold">Decision</th>
                <th className="px-4 py-3 font-semibold">Status</th>
                <th className="px-4 py-3 font-semibold">Signals</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading && items.length === 0 ? (
                <tr>
                  <td colSpan={10} className="px-4 py-12 text-center text-slate-400">
                    Loading claims…
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={10} className="px-4 py-12 text-center text-slate-500">
                    No claims found matching your filters. Upload a claim to begin.
                  </td>
                </tr>
              ) : (
                items.map((c) => (
                  <tr
                    key={c.claim_id}
                    onClick={() => onSelectClaim(c.claim_id)}
                    className="hover:bg-teal-50/40 cursor-pointer transition-colors"
                  >
                    <td className="px-4 py-3 font-mono font-semibold text-navy-900">{c.claim_id}</td>
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-900">{c.patient_name || 'Pending OCR…'}</div>
                      <div className="text-[11px] text-slate-500 font-mono">{c.policy_number || '—'}</div>
                    </td>
                    <td className="px-4 py-3 tabular-nums text-slate-700">{c.admission_date || '—'}</td>
                    <td className="px-4 py-3 text-slate-700 max-w-[180px] truncate">{c.diagnosis || '—'}</td>
                    <td className="px-4 py-3"><ClaimTypeBadge claimType={c.claim_type} /></td>
                    <td className="px-4 py-3 text-right tabular-nums text-slate-700">{formatINR(c.total_billed)}</td>
                    <td className="px-4 py-3 text-right tabular-nums font-semibold text-navy-900">{formatINR(c.payable_amount)}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1">
                        <DecisionBadge decision={c.decision} />
                        {c.officer_overridden && (
                          <span className="text-[10px] font-semibold text-amber-700" title="Overridden by officer">
                            OVR
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="space-y-1">
                        <StatusBadge status={c.status} />
                        {(c.status === 'queued' || c.status === 'processing') && (
                          <div className="w-20 h-1 bg-slate-100 rounded-full overflow-hidden">
                            <div className="h-full bg-teal-500 transition-all" style={{ width: `${c.progress_pct}%` }} />
                          </div>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3"><FraudBadge flags={c.fraud_flags} /></td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="px-4 py-3 border-t border-slate-100 bg-slate-50/60 flex items-center justify-between text-xs text-slate-600">
          <span>
            Page {page} of {pages} ({total} total)
          </span>
          <div className="flex gap-1.5">
            <button
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-200 bg-white disabled:opacity-40 hover:bg-slate-50"
            >
              <ChevronLeft className="w-3.5 h-3.5" /> Prev
            </button>
            <button
              disabled={page >= pages}
              onClick={() => setPage((p) => p + 1)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-200 bg-white disabled:opacity-40 hover:bg-slate-50"
            >
              Next <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
