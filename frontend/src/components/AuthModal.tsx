import React, { useState } from 'react'
import { Lock, X } from 'lucide-react'
import { api, saveAuth } from '../api'
import type { UserInfo } from '../types'

interface AuthModalProps {
  open: boolean
  onClose: () => void
  onAuthenticated: (user: UserInfo) => void
}

export function AuthModal({ open, onClose, onAuthenticated }: AuthModalProps) {
  const [username, setUsername] = useState('officer')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  if (!open) return null

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoading(true)
    setError(null)
    try {
      const res = await api.login(username, password)
      saveAuth(res.access_token, res.user)
      onAuthenticated(res.user)
      setPassword('')
      onClose()
    } catch (err: any) {
      setError(err.message || 'Sign in failed')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-xl border border-slate-200 shadow-2xl w-full max-w-sm">
        <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2 text-navy-900 font-bold text-sm">
            <Lock className="w-4 h-4 text-teal-600" />
            Officer Sign In
          </div>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100 text-slate-500">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={submit} className="p-5 space-y-3">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Username</label>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-teal-500"
              placeholder="officer / senior / admin"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Password</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-teal-500"
              placeholder="Enter password from .env"
            />
          </div>
          <div className="text-[11px] text-slate-500 bg-slate-50 border border-slate-200 rounded p-2">
            Demo roles: <code className="font-mono">officer</code>, <code className="font-mono">senior</code>,{' '}
            <code className="font-mono">admin</code> (configured via env vars).
          </div>
          {error && <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded px-2.5 py-1.5">{error}</div>}
          <button
            type="submit"
            disabled={loading}
            className="w-full py-2 rounded-lg bg-navy-900 hover:bg-navy-800 text-white text-sm font-semibold disabled:opacity-60"
          >
            {loading ? 'Signing in…' : 'Sign In'}
          </button>
        </form>
      </div>
    </div>
  )
}
