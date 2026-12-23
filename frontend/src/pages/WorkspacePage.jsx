import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'
import {
  ArrowLeft,
  ExternalLink,
  LayoutDashboard,
  Search,
  MessageSquareQuote,
  Network,
  AlertCircle,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { listSnapshots } from '../services/apiClient'
import { shortSha } from '../services/formatters'
import OverviewTab from '../components/workspace/OverviewTab'
import SearchTab from '../components/workspace/SearchTab'
import AskTab from '../components/workspace/AskTab'
import DependenciesTab from '../components/workspace/DependenciesTab'

const TABS = [
  { id: 'overview', Icon: LayoutDashboard },
  { id: 'search', Icon: Search },
  { id: 'ask', Icon: MessageSquareQuote },
  { id: 'dependencies', Icon: Network },
]

export default function WorkspacePage() {
  const { owner, repo } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const location = useLocation()
  const { t } = useTranslation()

  const repository = `${owner}/${repo}`
  const indexResult =
    location.state?.indexResult?.repository === repository
      ? location.state.indexResult
      : null

  const [snapshots, setSnapshots] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [activeTab, setActiveTab] = useState('overview')

  useEffect(() => {
    let active = true
    setLoading(true)
    setError(null)
    listSnapshots(repository)
      .then((res) => {
        if (!active) return
        setSnapshots(res?.snapshots || [])
      })
      .catch((err) => {
        if (!active) return
        setError(err.message)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [repository])

  const requestedCommit = searchParams.get('commit') || indexResult?.commit_sha || ''
  const selectedSnapshot = useMemo(() => {
    if (!snapshots.length) return null
    if (requestedCommit) {
      const exact = snapshots.find((s) => s.commit_sha === requestedCommit)
      if (exact) return exact
    }
    return snapshots[0]
  }, [snapshots, requestedCommit])

  const activeCommitSha = selectedSnapshot?.commit_sha || indexResult?.commit_sha || ''

  const handleCommitChange = (nextSha) => {
    setSearchParams({ commit: nextSha })
  }

  return (
    <main className="mx-auto max-w-6xl px-6 py-10">
      <Link
        to="/"
        className="inline-flex items-center gap-1.5 text-xs font-medium text-[#57534E] transition-colors hover:text-[#111110]"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
        <span>{t('workspace.backHome')}</span>
      </Link>

      {/* Compact Repository Header */}
      <div className="mt-5 flex flex-col gap-3 border-b border-[#E7E5E4] pb-5 md:flex-row md:items-end md:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="font-mono text-2xl font-semibold tracking-[-0.02em] text-[#111110]">
              {repository}
            </h1>
            {(selectedSnapshot || indexResult) && (
              <span className="inline-flex items-center rounded-md border border-[#BFDBFE] bg-[#EFF6FF] px-2 py-0.5 text-[11px] font-medium text-[#2563EB]">
                {indexResult?.replaced_existing
                  ? t('workspace.statusReplaced')
                  : t('workspace.statusIndexed')}
              </span>
            )}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-[#78716C]">
            <a
              href={`https://github.com/${repository}`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-[#2563EB] hover:underline"
            >
              <span>{t('workspace.viewOnGitHub')}</span>
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
            {selectedSnapshot?.indexed_at && (
              <span>
                {t('workspace.lastIndexed')}:{' '}
                {new Date(selectedSnapshot.indexed_at).toLocaleString()}
              </span>
            )}
          </div>
        </div>

        {snapshots.length > 1 && (
          <label className="flex items-center gap-2 text-xs text-[#57534E]">
            <span>{t('workspace.commitLabel')}</span>
            <select
              value={activeCommitSha}
              onChange={(e) => handleCommitChange(e.target.value)}
              className="h-8 rounded-md border border-[#D6D3D1] bg-white px-2.5 font-mono text-xs text-[#111110] focus:border-[#2563EB] focus:outline-none"
            >
              {snapshots.map((snap) => (
                <option key={snap.commit_sha} value={snap.commit_sha}>
                  {shortSha(snap.commit_sha)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {loading && !indexResult && (
        <p className="py-16 text-center text-sm text-[#78716C]">
          {t('workspace.loadingSnapshots')}
        </p>
      )}

      {error && !indexResult && (
        <div
          role="alert"
          className="mt-6 flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {!loading && !error && !selectedSnapshot && !indexResult && (
        <div className="mt-8 rounded-lg border border-[#E7E5E4] bg-white p-8 text-center">
          <h2 className="text-base font-semibold text-[#111110]">
            {t('workspace.noSnapshotsTitle')}
          </h2>
          <p className="mt-2 text-sm text-[#57534E]">
            {t('workspace.noSnapshotsBody', { repo: repository })}
          </p>
          <Link
            to="/"
            className="mt-5 inline-flex items-center rounded-md bg-[#2563EB] px-4 py-2 text-sm font-medium text-white hover:bg-[#1D4ED8]"
          >
            {t('workspace.backHome')}
          </Link>
        </div>
      )}

      {(selectedSnapshot || indexResult) && (
        <div className="mt-6">
          {/* V1 Workspace navigation: Overview, Code Search, Ask Repository, Dependencies */}
          <nav
            aria-label="Workspace"
            className="flex gap-1 overflow-x-auto border-b border-[#E7E5E4]"
          >
            {TABS.map(({ id, Icon }) => {
              const active = activeTab === id
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setActiveTab(id)}
                  aria-current={active ? 'page' : undefined}
                  className={`inline-flex shrink-0 items-center gap-1.5 border-b-2 px-3.5 py-2.5 text-xs font-medium transition-colors cursor-pointer ${
                    active
                      ? 'border-[#2563EB] text-[#111110]'
                      : 'border-transparent text-[#57534E] hover:text-[#111110]'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{t(`workspace.tabs.${id}`)}</span>
                </button>
              )
            })}
          </nav>

          <div className="mt-8">
            {activeTab === 'overview' && (
              <OverviewTab
                key={`overview:${repository}:${activeCommitSha}`}
                repository={repository}
                commitSha={activeCommitSha}
                snapshot={selectedSnapshot}
                indexResult={indexResult}
                onNavigateTab={setActiveTab}
              />
            )}
            {activeTab === 'search' && (
              <SearchTab
                key={`search:${repository}:${activeCommitSha}`}
                repository={repository}
                commitSha={activeCommitSha}
              />
            )}
            {activeTab === 'ask' && (
              <AskTab
                key={`ask:${repository}:${activeCommitSha}`}
                repository={repository}
                commitSha={activeCommitSha}
              />
            )}
            {activeTab === 'dependencies' && (
              <DependenciesTab
                key={`deps:${repository}:${activeCommitSha}`}
                repository={repository}
                commitSha={activeCommitSha}
              />
            )}
          </div>
        </div>
      )}
    </main>
  )
}
