import React, { useState } from 'react'
import { FileUp, X } from 'lucide-react'
import { api } from '../api'

interface UploadModalProps {
  open: boolean
  onClose: () => void
  onUploaded: (claimId: string) => void
}

export function UploadModal({ open, onClose, onUploaded }: UploadModalProps) {
  const [claimId, setClaimId] = useState('')
  const [policyNumber, setPolicyNumber] = useState('')
  const [network, setNetwork] = useState<string>('')
  const [files, setFiles] = useState<File[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (!open) return null

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (files.length === 0) {
      setError('Please select at least one PDF, PNG, or JPG document.')
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const fd = new FormData()
      if (claimId.trim()) fd.append('claim_id', claimId.trim())
      if (policyNumber.trim()) fd.append('policy_number', policyNumber.trim())
      if (network !== '') fd.append('network', network)
      files.forEach((f) => fd.append('files', f))
      const created = await api.uploadClaim(fd)
      setClaimId('')
      setPolicyNumber('')
      setNetwork('')
      setFiles([])
      onUploaded(created.claim_id)
      onClose()
    } catch (err: any) {
      setError(err.message || 'Upload failed')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-xl border border-slate-200 shadow-2xl w-full max-w-lg">
        <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-navy-900">Upload New Claim</h2>
            <p className="text-xs text-slate-500">Multi-file PDF, PNG, JPG ingestion with local OCR</p>
          </div>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100 text-slate-500">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Claim ID (optional)</label>
              <input
                type="text"
                value={claimId}
                onChange={(e) => setClaimId(e.target.value)}
                placeholder="Auto-generated"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:ring-2 focus:ring-teal-500 focus:border-teal-500 outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Policy Number (optional)</label>
              <input
                type="text"
                value={policyNumber}
                onChange={(e) => setPolicyNumber(e.target.value)}
                placeholder="e.g. STH2400074"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:ring-2 focus:ring-teal-500 focus:border-teal-500 outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Hospital Network Status</label>
            <select
              value={network}
              onChange={(e) => setNetwork(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:ring-2 focus:ring-teal-500 focus:border-teal-500 outline-none bg-white"
            >
              <option value="">Unknown (officer can confirm later)</option>
              <option value="true">Network Hospital (empanelled)</option>
              <option value="false">Non-Network Hospital (+15% co-pay from Jan 2027)</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Medical Documents</label>
            <label className="flex flex-col items-center justify-center border-2 border-dashed border-slate-300 rounded-xl p-6 cursor-pointer hover:border-teal-500 hover:bg-teal-50/40 transition-colors">
              <FileUp className="w-7 h-7 text-teal-600 mb-2" />
              <span className="text-sm font-medium text-slate-700">Click to select PDF / PNG / JPG files</span>
              <span className="text-xs text-slate-500 mt-0.5">Up to 25 MB per file · Scanned PDFs & phone photos supported</span>
              <input
                type="file"
                multiple
                accept=".pdf,.png,.jpg,.jpeg"
                className="hidden"
                onChange={(e) => setFiles(Array.from(e.target.files || []))}
              />
            </label>
            {files.length > 0 && (
              <ul className="mt-2 space-y-1 text-xs text-slate-700 max-h-28 overflow-y-auto">
                {files.map((f, i) => (
                  <li key={i} className="flex justify-between bg-slate-50 px-2.5 py-1 rounded border border-slate-200">
                    <span className="truncate">{f.name}</span>
                    <span className="text-slate-400 ml-2">{(f.size / 1024).toFixed(0)} KB</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {error && (
            <div className="rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs px-3 py-2">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-200 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 disabled:opacity-60 text-white text-sm font-semibold"
            >
              {submitting ? 'Uploading…' : 'Upload & Process'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
