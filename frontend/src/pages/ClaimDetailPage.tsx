import React, { useEffect, useState } from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  Calculator,
  CheckCircle2,
  Edit3,
  MessageSquare,
  RefreshCw,
  Send,
  Shield,
  Sparkles,
} from 'lucide-react'
import { api, formatINR } from '../api'
import { DocumentViewer } from '../components/DocumentViewer'
import { ClaimTypeBadge, DecisionBadge, FraudBadge, StatusBadge } from '../components/StatusBadge'
import type { ClaimDetail, ExtractedFieldInfo, UserInfo } from '../types'

interface ClaimDetailPageProps {
  claimId: string
  user: UserInfo | null
  onRequireAuth: () => void
  onBack: () => void
}

export function ClaimDetailPage({ claimId, user, onRequireAuth, onBack }: ClaimDetailPageProps) {
  const [claim, setClaim] = useState<ClaimDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  // Document viewer focus state
  const [selDocId, setSelDocId] = useState<number | null>(null)
  const [selPageNum, setSelPageNum] = useState(1)
  const [hlBbox, setHlBbox] = useState<[number, number, number, number] | null>(null)
  const [hlLabel, setHlLabel] = useState<string | undefined>(undefined)

  // Right panel tabs
  const [tab, setTab] = useState<'breakdown' | 'fields' | 'actions' | 'soap' | 'chat'>('breakdown')

  // Officer action form
  const [actionType, setActionType] = useState<'approve' | 'override_decision' | 'override_amount'>('approve')
  const [ovrDecision, setOvrDecision] = useState('partial')
  const [ovrAmount, setOvrAmount] = useState('')
  const [actionReason, setActionReason] = useState('')

  // Field edit form
  const [editField, setEditField] = useState('diagnosis')
  const [editValue, setEditValue] = useState('')
  const [editReason, setEditReason] = useState('')

  // Chat state
  const [chatQ, setChatQ] = useState('')
  const [chatHistory, setChatHistory] = useState<Array<{ q: string; a: string; citations: any[] }>>([])
  const [busy, setBusy] = useState(false)

  const load = async () => {
    try {
      const data = await api.getClaim(claimId)
      setClaim(data)
      if (!selDocId && data.documents.length > 0) {
        setSelDocId(data.documents[0].id)
        setSelPageNum(1)
      }
      if (ovrAmount === '' && data.payable_amount !== null) {
        setOvrAmount(String(data.payable_amount))
      }
      if (data.decision) setOvrDecision(data.decision)
      setError(null)
    } catch (err: any) {
      setError(err.message || 'Failed to load claim')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [claimId])

  useEffect(() => {
    if (!claim) return
    if (claim.status === 'queued' || claim.status === 'processing' || claim.soap_sync_status === 'pending') {
      const t = setInterval(load, 3000)
      return () => clearInterval(t)
    }
  }, [claim?.status, claim?.soap_sync_status])

  const focusField = (ef: ExtractedFieldInfo) => {
    if (ef.source_document_id) {
      setSelDocId(ef.source_document_id)
      setSelPageNum(ef.source_page_number || 1)
      setHlBbox(ef.bbox)
      setHlLabel(`${ef.field_name}: ${ef.field_value || ''}`)
    }
  }

  const handleDecisionSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!user) return onRequireAuth()
    setBusy(true); setNotice(null); setError(null)
    try {
      const updated = await api.submitDecision(claimId, {
        action: actionType,
        decision: actionType === 'override_decision' ? ovrDecision : undefined,
        payable_amount: actionType !== 'approve' && ovrAmount ? Number(ovrAmount) : undefined,
        reason: actionReason,
      })
      setClaim(updated)
      setActionReason('')
      setNotice('Decision recorded and written to immutable audit trail.')
    } catch (err: any) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleFieldEdit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!user) return onRequireAuth()
    setBusy(true); setNotice(null); setError(null)
    try {
      const updated = await api.correctField(claimId, {
        field_name: editField,
        new_value: editValue,
        reason: editReason,
        recalculate: true,
      })
      setClaim(updated)
      setEditValue(''); setEditReason('')
      setNotice(`Updated '${editField}' and re-adjudicated deterministically.`)
    } catch (err: any) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleNetworkToggle = async (netVal: boolean) => {
    if (!user) return onRequireAuth()
    const reason = window.prompt(`Reason for setting hospital network = ${netVal ? 'NETWORK' : 'NON-NETWORK'}:`, 'Confirmed against Starr empanelment directory')
    if (!reason || reason.trim().length < 3) return
    setBusy(true); setNotice(null); setError(null)
    try {
      const updated = await api.updateNetwork(claimId, { network: netVal, reason, recalculate: true })
      setClaim(updated)
      setNotice(`Hospital network updated to ${netVal ? 'Network' : 'Non-network'} and claim recalculated.`)
    } catch (err: any) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleSoapSync = async (reconcile = false) => {
    if (!user) return onRequireAuth()
    setBusy(true); setNotice(null); setError(null)
    try {
      const res = await api.soapSync(claimId, reconcile)
      setNotice(reconcile ? `SOAP reconcile status: ${res.status}` : `SOAP sync queued (RequestId: ${res.request_id})`)
      await load()
    } catch (err: any) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleChat = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!chatQ.trim()) return
    const q = chatQ.trim()
    setChatQ('')
    try {
      const res = await api.chat(claimId, q)
      setChatHistory((h) => [...h, { q, a: res.answer, citations: res.citations }])
    } catch (err: any) {
      setError(err.message)
    }
  }

  if (loading) {
    return <div className="py-20 text-center text-sm text-slate-500">Loading claim workbench…</div>
  }
  if (!claim) {
    return <div className="py-20 text-center text-sm text-rose-600">{error || 'Claim not found'}</div>
  }

  const calc = claim.rule_snapshot?.calculation_summary || {}

  return (
    <div className="space-y-4">
      {/* Top Bar */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={onBack}
            className="p-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-600"
            title="Back to queue"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-lg font-bold font-mono text-navy-900">{claim.claim_id}</h1>
              <StatusBadge status={claim.status} />
              <DecisionBadge decision={claim.decision} />
              <ClaimTypeBadge claimType={claim.claim_type} />
              <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-mono border border-slate-200">
                {claim.policy_version || 'pending'}
              </span>
              {claim.officer_overridden && (
                <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 text-[11px] font-semibold border border-amber-200">
                  Officer Overridden
                </span>
              )}
            </div>
            <div className="text-xs text-slate-500 mt-1">
              <strong className="text-slate-700">{claim.patient_name || 'Unknown patient'}</strong> ·{' '}
              Policy <span className="font-mono">{claim.policy_number || '—'}</span> ({claim.policy_plan || 'Unknown plan'}) ·{' '}
              {claim.hospital_name || 'Unknown hospital'} ·{' '}
              Network:{' '}
              <strong className={claim.network === false ? 'text-rose-700' : claim.network === true ? 'text-emerald-700' : 'text-amber-700'}>
                {claim.network === true ? 'Yes' : claim.network === false ? 'No' : 'Unknown'}
              </strong>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-5">
          <div className="text-right">
            <div className="text-[11px] text-slate-500">Total Billed</div>
            <div className="text-base font-bold text-slate-700 tabular-nums">{formatINR(claim.total_billed)}</div>
          </div>
          <div className="text-right pl-5 border-l border-slate-200">
            <div className="text-[11px] text-teal-700 font-semibold">Final Payable</div>
            <div className="text-2xl font-bold text-navy-900 tabular-nums">{formatINR(claim.payable_amount)}</div>
          </div>
        </div>
      </div>

      {/* Processing Progress Banner */}
      {(claim.status === 'queued' || claim.status === 'processing') && (
        <div className="bg-sky-50 border border-sky-200 rounded-xl p-3 flex items-center gap-3 text-xs text-sky-800">
          <RefreshCw className="w-4 h-4 animate-spin" />
          <div className="flex-1">
            <div className="font-semibold">Processing claim ({claim.progress_stage}) — {claim.progress_pct}%</div>
            <div className="mt-1 h-1.5 bg-sky-100 rounded-full overflow-hidden">
              <div className="h-full bg-sky-600 transition-all" style={{ width: `${claim.progress_pct}%` }} />
            </div>
          </div>
        </div>
      )}

      {notice && (
        <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-lg px-4 py-2 text-xs flex justify-between">
          <span>{notice}</span>
          <button onClick={() => setNotice(null)} className="font-bold">×</button>
        </div>
      )}
      {error && (
        <div className="bg-rose-50 border border-rose-200 text-rose-700 rounded-lg px-4 py-2 text-xs flex justify-between">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="font-bold">×</button>
        </div>
      )}

      {/* Fraud Signals Banner */}
      {claim.fraud_signals.length > 0 && (
        <div className="bg-rose-50 border border-rose-200 rounded-xl p-4 space-y-2">
          <div className="flex items-center gap-2 text-rose-800 font-bold text-sm">
            <AlertTriangle className="w-4 h-4" />
            {claim.fraud_signals.length} Suspicious Signal(s) — Officer Review Required (Clause 7.4)
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {claim.fraud_signals.map((f) => (
              <div key={f.id} className="bg-white rounded-lg border border-rose-200 p-3 text-xs">
                <div className="flex items-center justify-between mb-1">
                  <span className="font-mono font-bold text-rose-700">{f.flag_type}</span>
                  <span className="uppercase text-[10px] font-semibold px-1.5 py-0.5 rounded bg-rose-100 text-rose-800">
                    {f.severity}
                  </span>
                </div>
                <div className="font-medium text-slate-900">{f.summary}</div>
                <div className="text-slate-600 mt-1">{f.explanation}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Main Split Workbench */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        {/* Left: Document Viewer */}
        <div className="xl:col-span-6">
          <DocumentViewer
            documents={claim.documents}
            selectedDocId={selDocId}
            selectedPageNum={selPageNum}
            highlightBbox={hlBbox}
            highlightLabel={hlLabel}
            onSelectPage={(docId, pnum) => {
              setSelDocId(docId); setSelPageNum(pnum); setHlBbox(null); setHlLabel(undefined)
            }}
          />
        </div>

        {/* Right: Structured Review Tabs */}
        <div className="xl:col-span-6 bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden flex flex-col">
          <div className="flex border-b border-slate-200 bg-slate-50 overflow-x-auto">
            {[
              { id: 'breakdown', label: 'Calculation & Rules', icon: <Calculator className="w-3.5 h-3.5" /> },
              { id: 'fields', label: 'Extracted Fields', icon: <Edit3 className="w-3.5 h-3.5" /> },
              { id: 'actions', label: 'Officer Actions', icon: <CheckCircle2 className="w-3.5 h-3.5" /> },
              { id: 'soap', label: 'SOAP Sync', icon: <Send className="w-3.5 h-3.5" /> },
              { id: 'chat', label: 'Claim Copilot', icon: <MessageSquare className="w-3.5 h-3.5" /> },
            ].map((t) => (
              <button
                key={t.id}
                onClick={() => setTab(t.id as any)}
                className={`shrink-0 flex items-center gap-1.5 px-4 py-3 text-xs font-semibold border-b-2 transition-colors ${
                  tab === t.id
                    ? 'border-teal-600 text-teal-700 bg-white'
                    : 'border-transparent text-slate-600 hover:text-navy-900'
                }`}
              >
                {t.icon}
                {t.label}
              </button>
            ))}
          </div>

          <div className="p-5 space-y-5 max-h-[760px] overflow-y-auto">
            {/* TAB: CALCULATION BREAKDOWN */}
            {tab === 'breakdown' && (
              <>
                <div className="rounded-lg bg-navy-900 text-white p-4 flex flex-wrap justify-between gap-3">
                  <div>
                    <div className="text-[11px] text-teal-300 font-semibold uppercase tracking-wide">
                      Deterministic Adjudication Result
                    </div>
                    <div className="text-sm font-semibold mt-1">{claim.decision_reason || 'Pending calculation'}</div>
                    <div className="flex flex-wrap gap-1.5 mt-2">
                      {(claim.policy_clauses || []).map((c) => (
                        <span key={c} className="px-2 py-0.5 rounded bg-navy-800 border border-navy-700 text-[11px] font-mono text-teal-300">
                          Clause {c}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="text-[11px] text-slate-300">Auto Recommendation</div>
                    <div className="text-xl font-bold tabular-nums">{formatINR(claim.auto_payable_amount)}</div>
                    <div className="text-xs uppercase text-teal-300 font-semibold">{claim.auto_decision || '—'}</div>
                  </div>
                </div>

                {/* Key Metadata Grid */}
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
                  {[
                    ['Admission Date', claim.admission_date || '—'],
                    ['Discharge Date', claim.discharge_date || '—'],
                    ['Stay Days', claim.stay_days ?? '—'],
                    ['Diagnosis', claim.diagnosis || '—'],
                    ['Sum Insured', formatINR(claim.policy_sum_insured)],
                    ['Policy Start', claim.first_policy_start_date || '—'],
                    ['Room Rate/Day', formatINR(claim.room_rate_per_day)],
                    ['Room Limit/Day', formatINR(calc.room_rent_limit_per_day)],
                    ['Effective Co-pay', calc.effective_copay_pct !== undefined ? `${calc.effective_copay_pct}%` : '—'],
                  ].map(([k, v]) => (
                    <div key={String(k)} className="bg-slate-50 rounded-lg border border-slate-200 p-2.5">
                      <div className="text-[10px] text-slate-500 uppercase font-semibold">{k}</div>
                      <div className="font-semibold text-navy-900 mt-0.5 truncate">{v}</div>
                    </div>
                  ))}
                </div>

                {/* Deductions Table */}
                <div>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">
                    Itemized Policy Deductions ({claim.deductions.length})
                  </h3>
                  {claim.deductions.length === 0 ? (
                    <div className="text-xs text-slate-500 bg-slate-50 rounded-lg border border-slate-200 p-4">
                      No deductions applied — full billed amount is payable.
                    </div>
                  ) : (
                    <div className="border border-slate-200 rounded-lg overflow-hidden">
                      <table className="w-full text-xs">
                        <thead className="bg-slate-50 text-slate-500 text-[10px] uppercase border-b border-slate-200">
                          <tr>
                            <th className="px-3 py-2 text-left">Rule / Clause</th>
                            <th className="px-3 py-2 text-left">Item</th>
                            <th className="px-3 py-2 text-right">Original</th>
                            <th className="px-3 py-2 text-right">Deducted</th>
                            <th className="px-3 py-2 text-right">Remaining</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {claim.deductions.map((d) => (
                            <tr key={d.id} className="hover:bg-slate-50">
                              <td className="px-3 py-2">
                                <div className="font-mono font-semibold text-teal-700">Cl. {d.clause_ref}</div>
                                <div className="text-[10px] text-slate-400">{d.policy_document} p.{d.policy_page}</div>
                              </td>
                              <td className="px-3 py-2">
                                <div className="font-medium text-slate-900">{d.line_item_name || d.category}</div>
                                <div className="text-[11px] text-slate-500">{d.reason}</div>
                              </td>
                              <td className="px-3 py-2 text-right tabular-nums text-slate-700">{formatINR(d.original_amount)}</td>
                              <td className="px-3 py-2 text-right tabular-nums font-semibold text-rose-700">-{formatINR(d.deduction_amount)}</td>
                              <td className="px-3 py-2 text-right tabular-nums font-medium text-navy-900">{formatINR(d.remaining_amount)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                {/* Line Items */}
                {claim.line_items.length > 0 && (
                  <div>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">
                      Extracted Bill Line Items ({claim.line_items.length})
                    </h3>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs">
                      {claim.line_items.map((it, idx) => (
                        <button
                          key={idx}
                          onClick={() => {
                            if (it.source_document_id) {
                              setSelDocId(it.source_document_id)
                              setSelPageNum(it.source_page_number || 1)
                              setHlBbox(it.bbox || null)
                              setHlLabel(it.name)
                            }
                          }}
                          className="flex justify-between px-3 py-1.5 rounded bg-slate-50 border border-slate-200 hover:border-teal-400 text-left"
                        >
                          <span className="truncate text-slate-700">{it.name}</span>
                          <span className="font-semibold tabular-nums ml-2 text-navy-900">{formatINR(it.amount)}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}

            {/* TAB: EXTRACTED FIELDS (clickable -> highlight source region) */}
            {tab === 'fields' && (
              <div className="space-y-4">
                <p className="text-xs text-slate-500">
                  Click any extracted field to jump directly to its source document, page, and highlighted OCR bounding box.
                </p>
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-lg overflow-hidden">
                  {claim.extracted_fields.map((ef) => (
                    <button
                      key={ef.id}
                      onClick={() => focusField(ef)}
                      className="w-full text-left px-3 py-2.5 hover:bg-teal-50/50 transition-colors flex items-start justify-between gap-3"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-mono font-semibold text-navy-900">{ef.field_name}</span>
                          {ef.edited_by_officer && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 font-semibold">
                              Edited
                            </span>
                          )}
                        </div>
                        <div className="text-sm font-medium text-slate-900 truncate">{ef.field_value || '—'}</div>
                        {ef.source_text && (
                          <div className="text-[11px] text-slate-500 truncate">“{ef.source_text}”</div>
                        )}
                      </div>
                      <div className="shrink-0 text-right text-[10px] text-slate-500">
                        <div>p.{ef.source_page_number || '?'}</div>
                        <div>{Math.round(ef.confidence * 100)}% conf</div>
                      </div>
                    </button>
                  ))}
                </div>

                {/* Officer Field Correction */}
                <form onSubmit={handleFieldEdit} className="bg-slate-50 rounded-lg border border-slate-200 p-4 space-y-3">
                  <h4 className="text-xs font-bold text-navy-900">Correct Extracted Field & Recalculate</h4>
                  <div className="grid grid-cols-2 gap-2">
                    <select
                      value={editField}
                      onChange={(e) => setEditField(e.target.value)}
                      className="rounded border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
                    >
                      {['diagnosis', 'admission_date', 'discharge_date', 'patient_name', 'patient_age', 'total_billed', 'room_rate_per_day', 'stay_days', 'is_daycare_phrase', 'is_accident', 'policy_number'].map((f) => (
                        <option key={f} value={f}>{f}</option>
                      ))}
                    </select>
                    <input
                      value={editValue}
                      onChange={(e) => setEditValue(e.target.value)}
                      placeholder="Corrected value"
                      required
                      className="rounded border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
                    />
                  </div>
                  <input
                    value={editReason}
                    onChange={(e) => setEditReason(e.target.value)}
                    placeholder="Mandatory reason for correction…"
                    required
                    minLength={3}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
                  />
                  <button
                    type="submit"
                    disabled={busy}
                    className="px-3 py-1.5 rounded bg-navy-900 text-white text-xs font-semibold hover:bg-navy-800 disabled:opacity-60"
                  >
                    Save Correction & Recalculate
                  </button>
                </form>
              </div>
            )}

            {/* TAB: OFFICER ACTIONS */}
            {tab === 'actions' && (
              <div className="space-y-4">
                {/* Network Toggle */}
                <div className="bg-slate-50 rounded-lg border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-navy-900">Hospital Network Status</div>
                    <div className="text-[11px] text-slate-500">
                      Current: <strong>{claim.network === true ? 'Network' : claim.network === false ? 'Non-Network' : 'Unknown'}</strong>
                      {' '}· Non-network adds 15% co-pay from 2027-01-01 (30% cap).
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => handleNetworkToggle(true)}
                      disabled={busy}
                      className="px-3 py-1.5 rounded text-xs font-semibold border border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                    >
                      Set Network
                    </button>
                    <button
                      onClick={() => handleNetworkToggle(false)}
                      disabled={busy}
                      className="px-3 py-1.5 rounded text-xs font-semibold border border-rose-300 bg-rose-50 text-rose-800 hover:bg-rose-100"
                    >
                      Set Non-Network
                    </button>
                  </div>
                </div>

                {/* Decision / Override Form */}
                <form onSubmit={handleDecisionSubmit} className="border border-slate-200 rounded-lg p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-bold text-navy-900">Approve or Override Recommendation</h4>
                    {!user && (
                      <button type="button" onClick={onRequireAuth} className="text-xs text-teal-700 font-semibold underline">
                        Sign in required
                      </button>
                    )}
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-xs">
                    {[
                      { id: 'approve', label: 'Approve Rec.' },
                      { id: 'override_decision', label: 'Override Decision' },
                      { id: 'override_amount', label: 'Override Amount' },
                    ].map((opt) => (
                      <button
                        type="button"
                        key={opt.id}
                        onClick={() => setActionType(opt.id as any)}
                        className={`py-2 px-2 rounded-lg border font-semibold ${
                          actionType === opt.id
                            ? 'bg-teal-600 text-white border-teal-600'
                            : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>

                  {actionType === 'override_decision' && (
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-600 mb-1">New Decision</label>
                      <select
                        value={ovrDecision}
                        onChange={(e) => setOvrDecision(e.target.value)}
                        className="w-full rounded border border-slate-300 px-3 py-2 text-xs bg-white"
                      >
                        <option value="approve">approve</option>
                        <option value="partial">partial</option>
                        <option value="reject">reject</option>
                        <option value="query">query</option>
                      </select>
                    </div>
                  )}

                  {actionType !== 'approve' && (
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-600 mb-1">New Payable Amount (INR)</label>
                      <input
                        type="number"
                        min={0}
                        step={1}
                        value={ovrAmount}
                        onChange={(e) => setOvrAmount(e.target.value)}
                        className="w-full rounded border border-slate-300 px-3 py-2 text-xs"
                        required
                      />
                    </div>
                  )}

                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">Mandatory Justification Reason</label>
                    <textarea
                      rows={2}
                      value={actionReason}
                      onChange={(e) => setActionReason(e.target.value)}
                      required
                      minLength={3}
                      placeholder="Explain clinical/policy basis for approval or override…"
                      className="w-full rounded border border-slate-300 px-3 py-2 text-xs"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={busy}
                    className="w-full py-2 rounded-lg bg-navy-900 hover:bg-navy-800 text-white text-xs font-semibold disabled:opacity-60"
                  >
                    Record Decision in Audit Trail
                  </button>
                </form>

                {/* History */}
                <div>
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">
                    Officer Action History ({claim.officer_actions.length})
                  </h4>
                  {claim.officer_actions.length === 0 ? (
                    <div className="text-xs text-slate-400">No officer actions logged yet.</div>
                  ) : (
                    <div className="space-y-2">
                      {claim.officer_actions.map((a) => (
                        <div key={a.id} className="bg-slate-50 rounded-lg border border-slate-200 p-3 text-xs">
                          <div className="flex justify-between font-semibold text-navy-900">
                            <span>{a.actor} ({a.actor_role}) — {a.action_type}</span>
                            <span className="text-slate-400 font-normal">{a.created_at?.slice(0, 19).replace('T', ' ')}</span>
                          </div>
                          <div className="text-slate-600 mt-1">Reason: {a.reason}</div>
                          <div className="text-[11px] text-slate-500 font-mono mt-1">
                            {JSON.stringify(a.previous_value)} → {JSON.stringify(a.new_value)}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* TAB: SOAP SYNC */}
            {tab === 'soap' && (
              <div className="space-y-4">
                <div className="bg-slate-50 rounded-lg border border-slate-200 p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="text-xs font-bold text-navy-900">Legacy Starr Health Core SOAP v1</div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        Status: <StatusBadge status={claim.soap_sync_status} />{' '}
                        {claim.soap_reference_number && (
                          <span className="ml-2 font-mono text-emerald-700 font-semibold">
                            Ref: {claim.soap_reference_number}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="flex gap-2">
                      <button
                        onClick={() => handleSoapSync(true)}
                        disabled={busy}
                        className="px-3 py-1.5 rounded border border-slate-300 bg-white text-xs font-medium hover:bg-slate-50"
                      >
                        Reconcile
                      </button>
                      <button
                        onClick={() => handleSoapSync(false)}
                        disabled={busy || claim.status !== 'ready'}
                        className="px-3 py-1.5 rounded bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold disabled:opacity-50"
                      >
                        Sync Decision Async
                      </button>
                    </div>
                  </div>
                  {claim.soap_request_id && (
                    <div className="text-[11px] text-slate-500 font-mono">Idempotency RequestId: {claim.soap_request_id}</div>
                  )}
                  {claim.soap_sync_error && (
                    <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded p-2">
                      {claim.soap_sync_error}
                    </div>
                  )}
                </div>

                <div>
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">
                    SOAP Integration Logs ({claim.soap_logs.length})
                  </h4>
                  {claim.soap_logs.length === 0 ? (
                    <div className="text-xs text-slate-400">No SOAP calls recorded for this claim yet.</div>
                  ) : (
                    <div className="border border-slate-200 rounded-lg overflow-hidden">
                      <table className="w-full text-[11px]">
                        <thead className="bg-slate-50 border-b border-slate-200 text-slate-500 uppercase">
                          <tr>
                            <th className="px-3 py-2 text-left">Operation</th>
                            <th className="px-3 py-2 text-left">Status</th>
                            <th className="px-3 py-2 text-left">Ref / Fault</th>
                            <th className="px-3 py-2 text-right">Latency</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {claim.soap_logs.map((sl) => (
                            <tr key={sl.id}>
                              <td className="px-3 py-2 font-mono">{sl.operation} (#{sl.attempt})</td>
                              <td className="px-3 py-2"><StatusBadge status={sl.status} /></td>
                              <td className="px-3 py-2 font-mono text-slate-600">
                                {sl.reference_number || sl.fault_code || sl.error_message || '—'}
                              </td>
                              <td className="px-3 py-2 text-right tabular-nums">{sl.duration_ms ? `${sl.duration_ms}ms` : '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* TAB: GROUNDED CLAIM CHAT */}
            {tab === 'chat' && (
              <div className="flex flex-col h-[500px]">
                <div className="flex items-center gap-2 text-xs text-teal-700 bg-teal-50 border border-teal-200 rounded-lg px-3 py-2 mb-3">
                  <Sparkles className="w-4 h-4 shrink-0" />
                  Document-grounded Q&A running 100% locally over extracted fields, OCR pages, deductions & policy rules.
                </div>

                <div className="flex-1 overflow-y-auto space-y-3 mb-3 pr-1">
                  {chatHistory.length === 0 && (
                    <div className="text-xs text-slate-500 space-y-1.5">
                      <p className="font-semibold text-slate-700">Try asking:</p>
                      {[
                        'Why was the payable amount deducted?',
                        'Are there any fraud flags on this claim?',
                        'Which policy version and claim type apply?',
                        'What is the sum insured and policy start date?',
                      ].map((prompt) => (
                        <button
                          key={prompt}
                          onClick={() => setChatQ(prompt)}
                          className="block w-full text-left px-3 py-1.5 rounded bg-slate-50 border border-slate-200 hover:border-teal-400"
                        >
                          {prompt}
                        </button>
                      ))}
                    </div>
                  )}
                  {chatHistory.map((item, i) => (
                    <div key={i} className="space-y-2">
                      <div className="ml-8 bg-navy-900 text-white rounded-lg px-3 py-2 text-xs">{item.q}</div>
                      <div className="mr-8 bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-xs whitespace-pre-wrap text-slate-800">
                        {item.a}
                      </div>
                    </div>
                  ))}
                </div>

                <form onSubmit={handleChat} className="flex gap-2">
                  <input
                    value={chatQ}
                    onChange={(e) => setChatQ(e.target.value)}
                    placeholder="Ask a question about this claim…"
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs focus:ring-2 focus:ring-teal-500 outline-none"
                  />
                  <button
                    type="submit"
                    className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold"
                  >
                    Ask
                  </button>
                </form>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
