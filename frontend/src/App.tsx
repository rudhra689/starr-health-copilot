import React, { useState } from 'react'
import { clearAuth, getSavedUser } from './api'
import { AuthModal } from './components/AuthModal'
import { Layout, type NavTab } from './components/Layout'
import { UploadModal } from './components/UploadModal'
import { AuditPage } from './pages/AuditPage'
import { ClaimDetailPage } from './pages/ClaimDetailPage'
import { DashboardPage } from './pages/DashboardPage'
import { PoliciesPage } from './pages/PoliciesPage'
import { QueuePage } from './pages/QueuePage'
import type { UserInfo } from './types'

export default function App() {
  const [tab, setTab] = useState<NavTab>('dashboard')
  const [selectedClaimId, setSelectedClaimId] = useState<string | null>(null)
  const [queuePreset, setQueuePreset] = useState<{ status?: string; decision?: string; fraud_flag?: string; claim_type?: string } | undefined>()
  const [uploadOpen, setUploadOpen] = useState(false)
  const [authOpen, setAuthOpen] = useState(false)
  const [user, setUser] = useState<UserInfo | null>(() => getSavedUser())

  const openClaim = (cid: string) => {
    setSelectedClaimId(cid)
    setTab('detail')
  }

  const navigateQueue = (preset?: { status?: string; decision?: string; fraud_flag?: string; claim_type?: string }) => {
    setQueuePreset(preset)
    setTab('queue')
  }

  return (
    <Layout
      activeTab={tab}
      onNavigate={(t) => {
        if (t !== 'queue') setQueuePreset(undefined)
        setTab(t)
      }}
      onOpenUpload={() => setUploadOpen(true)}
      user={user}
      onOpenAuth={() => setAuthOpen(true)}
      onLogout={() => {
        clearAuth()
        setUser(null)
      }}
    >
      {tab === 'dashboard' && <DashboardPage onNavigateQueue={navigateQueue} />}
      {tab === 'queue' && (
        <QueuePage
          key={JSON.stringify(queuePreset || {})}
          initialFilters={queuePreset}
          onSelectClaim={openClaim}
          onOpenUpload={() => setUploadOpen(true)}
        />
      )}
      {tab === 'detail' && selectedClaimId && (
        <ClaimDetailPage
          claimId={selectedClaimId}
          user={user}
          onRequireAuth={() => setAuthOpen(true)}
          onBack={() => setTab('queue')}
        />
      )}
      {tab === 'policies' && <PoliciesPage />}
      {tab === 'audit' && <AuditPage />}

      <UploadModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onUploaded={(cid) => openClaim(cid)}
      />
      <AuthModal
        open={authOpen}
        onClose={() => setAuthOpen(false)}
        onAuthenticated={(u) => setUser(u)}
      />
    </Layout>
  )
}
