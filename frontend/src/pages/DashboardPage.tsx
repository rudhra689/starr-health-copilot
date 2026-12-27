import React, { useEffect, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileText,
  IndianRupee,
  Loader2,
  RefreshCw,
  Timer,
} from 'lucide-react'
import { api, formatINR } from '../api'
import type { DashboardMetrics } from '../types'

interface DashboardPageProps {
  onNavigateQueue: (preset?: { status?: string; decision?: string; fraud_flag?: string; claim_type?: string }) => void
}

export function DashboardPage({ onNavigateQueue }: DashboardPageProps) {
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      setMetrics(await api.dashboard())
    } catch (err: any) {
      setError(err.message || 'Failed to load dashboard metrics')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    const t = setInterval(load, 8000)
    return () => clearInterval(t)
  }, [])

  if (loading && !metrics) {
    return (
      <div className="flex items-center justify-center py-20 text-slate-500 gap-2 text-sm">
        <Loader2 className="w-4 h-4 animate-spin" />
        Loading real-time metrics…
      </div>
    )
  }

  if (error || !metrics) {
    return (
      <div className="bg-rose-50 border border-rose-200 rounded-xl p-4 text-rose-700 text-sm">
        {error || 'Metrics unavailable'}
      </div>
    )
  }

  const kpis = [
    {
      label: 'Total Claims',
      value: metrics.total_claims,
      icon: <FileText className="w-4 h-4 text-navy-900" />,
      color: 'bg-white border-slate-200',
      onClick: () => onNavigateQueue(),
    },
    {
      label: 'Queued / Pending',
      value: metrics.pending_claims,
      icon: <Clock className="w-4 h-4 text-slate-600" />,
      color: 'bg-white border-slate-200',
      onClick: () => onNavigateQueue({ status: 'queued' }),
    },
    {
      label: 'Processing',
      value: metrics.processing_claims,
      icon: <Loader2 className={`w-4 h-4 text-sky-600 ${metrics.processing_claims > 0 ? 'animate-spin' : ''}`} />,
      color: 'bg-white border-sky-200',
      onClick: () => onNavigateQueue({ status: 'processing' }),
    },
    {
      label: 'Ready for Review',
      value: metrics.ready_for_review,
      icon: <CheckCircle2 className="w-4 h-4 text-teal-600" />,
      color: 'bg-white border-teal-200',
      onClick: () => onNavigateQueue({ status: 'ready' }),
    },
    {
      label: 'Flagged Claims',
      value: metrics.flagged_claims,
      icon: <AlertTriangle className="w-4 h-4 text-rose-600" />,
      color: 'bg-white border-rose-200',
      onClick: () => onNavigateQueue({ fraud_flag: 'any' }),
    },
    {
      label: 'Completed (Reviewed)',
      value: metrics.completed_claims,
      icon: <CheckCircle2 className="w-4 h-4 text-emerald-600" />,
      color: 'bg-white border-emerald-200',
      onClick: () => onNavigateQueue(),
    },
  ]

  const totalDec = Object.values(metrics.decision_breakdown).reduce((a, b) => a + b, 0) || 1
  const decColors: Record<string, string> = {
    approve: 'bg-emerald-500',
    partial: 'bg-amber-500',
    reject: 'bg-rose-500',
    query: 'bg-violet-500',
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-navy-900">Claims Operations Overview</h1>
          <p className="text-xs text-slate-500 mt-0.5">
            Live database metrics · Region: <code className="font-mono">{metrics.data_residency_region}</code>
          </p>
        </div>
        <button
          onClick={load}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-4">
        {kpis.map((k) => (
          <button
            key={k.label}
            onClick={k.onClick}
            className={`text-left rounded-xl border ${k.color} p-4 shadow-xs hover:shadow-md transition-shadow`}
          >
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-medium text-slate-500">{k.label}</span>
              {k.icon}
            </div>
            <div className="text-2xl font-bold text-navy-900 tabular-nums">{k.value}</div>
          </button>
        ))}
      </div>

      {/* Financials & Latency */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-500 mb-2">
            <IndianRupee className="w-4 h-4 text-teal-600" />
            Total Billed vs Recommended Payable
          </div>
          <div className="flex items-baseline gap-3">
            <span className="text-2xl font-bold text-navy-900 tabular-nums">
              {formatINR(metrics.total_payable_inr)}
            </span>
            <span className="text-xs text-slate-500 tabular-nums">
              of {formatINR(metrics.total_billed_inr)} billed
            </span>
          </div>
          <div className="mt-3 h-2 rounded-full bg-slate-100 overflow-hidden">
            <div
              className="h-full bg-teal-600 rounded-full"
              style={{
                width: `${
                  metrics.total_billed_inr > 0
                    ? Math.min(100, (metrics.total_payable_inr / metrics.total_billed_inr) * 100)
                    : 0
                }%`,
              }}
            />
          </div>
          <div className="mt-1.5 text-[11px] text-slate-500">
            Savings / deductions:{' '}
            <span className="font-semibold text-slate-700 tabular-nums">
              {formatINR(Math.max(0, metrics.total_billed_inr - metrics.total_payable_inr))}
            </span>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-500 mb-2">
            <Timer className="w-4 h-4 text-sky-600" />
            Average AI Processing Time
          </div>
          <div className="text-2xl font-bold text-navy-900 tabular-nums">
            {metrics.average_processing_time_ms !== null
              ? `${(metrics.average_processing_time_ms / 1000).toFixed(2)}s`
              : '—'}
          </div>
          <div className="text-xs text-slate-500 mt-2">
            End-to-end OCR, classification, extraction, fraud & deterministic adjudication per claim (vs ~4 days manual).
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-500 mb-2">
            <Clock className="w-4 h-4 text-amber-600" />
            Average Turnaround Time
          </div>
          <div className="text-2xl font-bold text-navy-900 tabular-nums">
            {metrics.average_turnaround_seconds !== null
              ? `${metrics.average_turnaround_seconds.toFixed(1)}s`
              : '—'}
          </div>
          <div className="text-xs text-slate-500 mt-2">
            Measured from claim ingestion to adjudicated ready state. Failed claims: {metrics.failed_claims}.
          </div>
        </div>
      </div>

      {/* Breakdowns */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <h3 className="text-sm font-bold text-navy-900 mb-3">Decision Breakdown</h3>
          <div className="space-y-3">
            {['approve', 'partial', 'reject', 'query'].map((d) => {
              const count = metrics.decision_breakdown[d] || 0
              const pct = Math.round((count / totalDec) * 100)
              return (
                <button
                  key={d}
                  onClick={() => onNavigateQueue({ decision: d })}
                  className="w-full text-left group"
                >
                  <div className="flex justify-between text-xs mb-1">
                    <span className="font-medium capitalize text-slate-700 group-hover:text-teal-700">{d}</span>
                    <span className="text-slate-500 tabular-nums">
                      {count} ({pct}%)
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div className={`h-full rounded-full ${decColors[d]}`} style={{ width: `${pct}%` }} />
                  </div>
                </button>
              )
            })}
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <h3 className="text-sm font-bold text-navy-900 mb-3">Claim Types & Policy Versions</h3>
          <div className="space-y-2 text-xs">
            <div className="flex justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-600">Inpatient Claims</span>
              <button
                onClick={() => onNavigateQueue({ claim_type: 'inpatient' })}
                className="font-bold text-navy-900 hover:text-teal-700 tabular-nums"
              >
                {metrics.claim_type_breakdown.inpatient || 0}
              </button>
            </div>
            <div className="flex justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-600">Day-Care Claims</span>
              <button
                onClick={() => onNavigateQueue({ claim_type: 'daycare' })}
                className="font-bold text-cyan-700 hover:underline tabular-nums"
              >
                {metrics.claim_type_breakdown.daycare || 0}
              </button>
            </div>
            {Object.entries(metrics.policy_version_breakdown).map(([ver, cnt]) => (
              <div key={ver} className="flex justify-between py-1.5 border-b border-slate-100">
                <span className="font-mono text-[11px] text-slate-600">{ver}</span>
                <span className="font-semibold text-navy-900 tabular-nums">{cnt}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <h3 className="text-sm font-bold text-navy-900 mb-3">Fraud Signals & SOAP Sync</h3>
          <div className="space-y-2 text-xs">
            {['duplicate_bill', 'impossible_dates', 'total_mismatch', 'name_age_mismatch'].map((flag) => (
              <div key={flag} className="flex justify-between py-1 border-b border-slate-100">
                <span className="font-mono text-[11px] text-slate-600">{flag}</span>
                <button
                  onClick={() => onNavigateQueue({ fraud_flag: flag })}
                  className={`font-bold tabular-nums ${
                    (metrics.fraud_flag_breakdown[flag] || 0) > 0 ? 'text-rose-600 hover:underline' : 'text-slate-400'
                  }`}
                >
                  {metrics.fraud_flag_breakdown[flag] || 0}
                </button>
              </div>
            ))}
            <div className="pt-2 mt-2 border-t border-slate-200 flex justify-between">
              <span className="text-slate-500">SOAP Synced / Pending / Failed</span>
              <span className="font-semibold text-navy-900 tabular-nums">
                {metrics.soap_sync_breakdown.synced || 0} / {metrics.soap_sync_breakdown.pending || 0} /{' '}
                {metrics.soap_sync_breakdown.failed || 0}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
