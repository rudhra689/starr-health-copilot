import React, { useEffect, useState } from 'react'
import { Shield } from 'lucide-react'
import { api, formatINR } from '../api'

export function PoliciesPage() {
  const [data, setData] = useState<any>(null)

  useEffect(() => {
    api.listPolicies().then(setData).catch(() => {})
  }, [])

  if (!data) return <div className="py-12 text-center text-sm text-slate-500">Loading policy configurations…</div>

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-navy-900">Versioned Policy Rules</h1>
        <p className="text-xs text-slate-500 mt-0.5">
          Exact rules extracted from Starr Health policy wordings · Admission-date cutoff:{' '}
          <code className="font-mono font-bold text-teal-700">{data.cutoff_date}</code>
        </p>
      </div>

      {/* Versions */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {data.versions.map((v: any) => (
          <div key={v.version_id} className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono font-bold text-navy-900 text-sm">{v.version_id}</span>
              <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-teal-50 text-teal-700 border border-teal-200">
                {v.effective_from} → {v.effective_to || 'Active'}
              </span>
            </div>
            <p className="text-xs text-slate-600">{v.description}</p>
            <div className="grid grid-cols-2 gap-2 pt-2 text-[11px]">
              <div className="bg-slate-50 rounded p-2 border border-slate-200">
                Day-care room-rent exempt: <strong>{v.daycare_exempt_room_rent ? 'Yes' : 'No'}</strong>
              </div>
              <div className="bg-slate-50 rounded p-2 border border-slate-200">
                Non-network co-pay: <strong>{Number(v.non_network_copay_pct) * 100}%</strong> (cap {Number(v.max_combined_copay_pct) * 100}%)
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Plan Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {data.plans.map((p: any) => (
          <div key={p.plan_key} className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-3">
            <div className="flex items-center gap-2">
              <Shield className="w-5 h-5 text-teal-600" />
              <div>
                <h3 className="font-bold text-navy-900 text-sm">{p.policy_name}</h3>
                <div className="text-[11px] text-slate-500 font-mono">UIN: {p.uin} · {p.source_document}</div>
              </div>
            </div>
            <div className="text-xs space-y-1.5 border-t border-slate-100 pt-3">
              <div className="flex justify-between">
                <span className="text-slate-500">Normal Room Limit (4.1)</span>
                <span className="font-semibold">
                  {p.room_rent_normal_flat ? `${formatINR(Number(p.room_rent_normal_flat))}/day` : `${Number(p.room_rent_normal_pct_si) * 100}% SI/day`}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">ICU Limit (4.1)</span>
                <span className="font-semibold">
                  {p.room_rent_icu_flat ? `${formatINR(Number(p.room_rent_icu_flat))}/day` : `${Number(p.room_rent_icu_pct_si) * 100}% SI/day`}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Cataract Sub-limit (4.3)</span>
                <span className="font-semibold">{formatINR(Number(p.cataract_sublimit_per_eye))}/eye</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Age/Plan Co-pay (6.1)</span>
                <span className="font-semibold">
                  {Number(p.age_copay_pct) * 100}%
                  {p.age_copay_min_age && p.age_copay_min_age > 0 ? ` (age ${p.age_copay_min_age}+)` : ''}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Initial / Specific Wait</span>
                <span className="font-semibold">{p.initial_waiting_days}d / {p.specific_waiting_months}m</span>
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
        <h3 className="text-sm font-bold text-navy-900 mb-2">Clause 5.1 Non-Payable Items</h3>
        <div className="flex flex-wrap gap-2">
          {data.non_payable_items.map((item: string) => (
            <span key={item} className="px-2.5 py-1 rounded-full bg-slate-100 border border-slate-200 text-xs text-slate-700 capitalize">
              {item}
            </span>
          ))}
        </div>
      </div>
    </div>
  )
}
