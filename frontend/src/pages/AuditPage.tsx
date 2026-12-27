import React, { useEffect, useState } from 'react'
import { RefreshCw, Search } from 'lucide-react'
import { api } from '../api'

export function AuditPage() {
  const [items, setItems] = useState<any[]>([])
  const [claimFilter, setClaimFilter] = useState('')
  const [loading, setLoading] = useState(true)

  const load = async (cid?: string) => {
    setLoading(true)
    try {
      const res = await api.listAudit(cid)
      setItems(res.items)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-navy-900">Append-Only Audit Trail</h1>
          <p className="text-xs text-slate-500">Every extraction, rule execution, officer override, and SOAP sync event</p>
        </div>
        <div className="flex gap-2">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
            <input
              value={claimFilter}
              onChange={(e) => setClaimFilter(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && load(claimFilter.trim() || undefined)}
              placeholder="Filter Claim ID…"
              className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
            />
          </div>
          <button
            onClick={() => load(claimFilter.trim() || undefined)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-xs font-medium hover:bg-slate-50"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-500 uppercase text-[10px]">
              <tr>
                <th className="px-4 py-3 text-left">Timestamp (UTC)</th>
                <th className="px-4 py-3 text-left">Event Type</th>
                <th className="px-4 py-3 text-left">Claim ID</th>
                <th className="px-4 py-3 text-left">Actor</th>
                <th className="px-4 py-3 text-left">Summary</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading && items.length === 0 ? (
                <tr><td colSpan={5} className="px-4 py-10 text-center text-slate-400">Loading audit events…</td></tr>
              ) : items.length === 0 ? (
                <tr><td colSpan={5} className="px-4 py-10 text-center text-slate-400">No audit events recorded.</td></tr>
              ) : (
                items.map((ev) => (
                  <tr key={ev.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5 font-mono text-[11px] text-slate-500 whitespace-nowrap">
                      {ev.created_at?.slice(0, 19).replace('T', ' ')}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px] font-semibold text-teal-700">{ev.event_type}</td>
                    <td className="px-4 py-2.5 font-mono font-semibold text-navy-900">{ev.claim_id || '—'}</td>
                    <td className="px-4 py-2.5 text-slate-700">{ev.actor}</td>
                    <td className="px-4 py-2.5 text-slate-800">{ev.summary}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
