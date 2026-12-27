import React from 'react'
import {
  Activity,
  FileText,
  LayoutDashboard,
  LogIn,
  LogOut,
  ScrollText,
  Shield,
  ShieldCheck,
  Upload,
} from 'lucide-react'
import type { UserInfo } from '../types'

export type NavTab = 'dashboard' | 'queue' | 'policies' | 'audit' | 'detail'

interface LayoutProps {
  activeTab: NavTab
  onNavigate: (tab: NavTab) => void
  onOpenUpload: () => void
  user: UserInfo | null
  onOpenAuth: () => void
  onLogout: () => void
  children: React.ReactNode
}

export function Layout({
  activeTab,
  onNavigate,
  onOpenUpload,
  user,
  onOpenAuth,
  onLogout,
  children,
}: LayoutProps) {
  const navItems: Array<{ id: NavTab; label: string; icon: React.ReactNode }> = [
    { id: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'queue', label: 'Claim Queue', icon: <FileText className="w-4 h-4" /> },
    { id: 'policies', label: 'Policy Rules', icon: <Shield className="w-4 h-4" /> },
    { id: 'audit', label: 'Audit Trail', icon: <ScrollText className="w-4 h-4" /> },
  ]

  return (
    <div className="min-h-screen flex bg-slate-50">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 bg-navy-900 text-slate-100 flex flex-col border-r border-navy-800">
        <div className="px-5 py-5 border-b border-navy-800 flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-teal-600 flex items-center justify-center shadow-sm">
            <Activity className="w-5 h-5 text-white" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight text-white">Starr Health</div>
            <div className="text-[11px] text-teal-400 font-medium">Claims Copilot v2.0</div>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1">
          {navItems.map((item) => {
            const active = activeTab === item.id || (activeTab === 'detail' && item.id === 'queue')
            return (
              <button
                key={item.id}
                onClick={() => onNavigate(item.id)}
                className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                  active
                    ? 'bg-teal-600 text-white shadow-sm'
                    : 'text-slate-300 hover:bg-navy-800 hover:text-white'
                }`}
              >
                {item.icon}
                {item.label}
              </button>
            )
          })}
        </nav>

        <div className="p-4 border-t border-navy-800 space-y-3">
          <button
            onClick={onOpenUpload}
            className="w-full flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg bg-teal-500 hover:bg-teal-600 text-white text-sm font-semibold transition-colors"
          >
            <Upload className="w-4 h-4" />
            New Claim
          </button>

          <div className="rounded-lg bg-navy-950/60 border border-navy-800 px-3 py-2.5 text-[11px] text-slate-300">
            <div className="flex items-center gap-1.5 text-teal-400 font-semibold mb-1">
              <ShieldCheck className="w-3.5 h-3.5" />
              India Data Residency
            </div>
            <div>Region: ap-south-1 (Mumbai)</div>
            <div>OCR: Local ONNX (Zero egress)</div>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 bg-white border-b border-slate-200 px-6 flex items-center justify-between sticky top-0 z-20">
          <div className="flex items-center gap-3 text-sm">
            <span className="font-semibold text-navy-900">
              {activeTab === 'dashboard' && 'Operations Dashboard'}
              {activeTab === 'queue' && 'Claims Processing Queue'}
              {activeTab === 'detail' && 'Claim Adjudication Workbench'}
              {activeTab === 'policies' && 'Versioned Policy Configuration'}
              {activeTab === 'audit' && 'Immutable Audit Trail'}
            </span>
            <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-teal-50 text-teal-700 border border-teal-200">
              Jan 2027 Addendum Active
            </span>
          </div>

          <div className="flex items-center gap-3">
            {user ? (
              <div className="flex items-center gap-3">
                <div className="text-right hidden sm:block">
                  <div className="text-xs font-semibold text-slate-900">{user.full_name}</div>
                  <div className="text-[11px] text-slate-500 capitalize">{user.role.replace('_', ' ')}</div>
                </div>
                <button
                  onClick={onLogout}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <LogOut className="w-3.5 h-3.5" />
                  Sign out
                </button>
              </div>
            ) : (
              <button
                onClick={onOpenAuth}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-navy-900 hover:bg-navy-800 text-white text-xs font-semibold"
              >
                <LogIn className="w-3.5 h-3.5" />
                Officer Sign In
              </button>
            )}
          </div>
        </header>

        <main className="flex-1 p-6 max-w-[1600px] w-full mx-auto">{children}</main>
      </div>
    </div>
  )
}
