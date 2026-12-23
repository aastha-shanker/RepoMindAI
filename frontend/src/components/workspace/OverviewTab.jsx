import { useEffect, useMemo, useState } from 'react'
import {
  FolderTree,
  Network,
  Package,
  Sparkles,
  Search,
  MessageSquareQuote,
  ExternalLink,
  ChevronRight,
  ChevronDown,
  AlertCircle,
  Loader2,
  CheckCircle2,
  HelpCircle,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { askRepository, getRepositoryDependencies } from '../../services/apiClient'
import { buildGitHubFileUrl, shortSha } from '../../services/formatters'

function deriveIntelligenceFromEdges(edges) {
  if (!edges || edges.length === 0) {
    return {
      directories: [],
      centralModules: [],
      externalPackages: [],
      sourceFileCount: 0,
    }
  }

  const allFiles = new Set()
  const dirStats = new Map()
  const moduleStats = new Map()
  const externalCounts = new Map()

  const touchDir = (filePath) => {
    const parts = filePath.split('/')
    const dir = parts.length > 1 ? parts.slice(0, -1).join('/') : '.'
    if (!dirStats.has(dir)) {
      dirStats.set(dir, { dir, files: new Set(), internal: 0, external: 0 })
    }
    return dirStats.get(dir)
  }

  const touchModule = (filePath) => {
    if (!moduleStats.has(filePath)) {
      moduleStats.set(filePath, { path: filePath, incoming: 0, outgoing: 0 })
    }
    return moduleStats.get(filePath)
  }

  for (const edge of edges) {
    allFiles.add(edge.source_path)
    const srcDir = touchDir(edge.source_path)
    srcDir.files.add(edge.source_path)

    if (edge.classification === 'internal' && edge.resolved_path) {
      allFiles.add(edge.resolved_path)
      const dstDir = touchDir(edge.resolved_path)
      dstDir.files.add(edge.resolved_path)

      srcDir.internal += 1
      touchModule(edge.source_path).outgoing += 1
      if (edge.resolved_path !== edge.source_path) {
        touchModule(edge.resolved_path).incoming += 1
      }
    } else if (edge.classification === 'external') {
      srcDir.external += 1
      const topPkg = (edge.module || edge.import_source || '').split('.')[0].split('/')[0]
      if (topPkg) {
        externalCounts.set(topPkg, (externalCounts.get(topPkg) || 0) + 1)
      }
    }
  }

  const directories = Array.from(dirStats.values())
    .map((d) => ({
      dir: d.dir,
      fileCount: d.files.size,
      internal: d.internal,
      external: d.external,
    }))
    .sort((a, b) => b.fileCount - a.fileCount || a.dir.localeCompare(b.dir))

  const centralModules = Array.from(moduleStats.values())
    .filter((m) => m.incoming > 0 || m.outgoing > 0)
    .sort(
      (a, b) =>
        b.incoming - a.incoming ||
        b.outgoing - a.outgoing ||
        a.path.localeCompare(b.path),
    )
    .slice(0, 8)

  const externalPackages = Array.from(externalCounts.entries())
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))
    .slice(0, 16)

  return {
    directories,
    centralModules,
    externalPackages,
    sourceFileCount: allFiles.size,
  }
}

export default function OverviewTab({
  repository,
  commitSha,
  snapshot,
  indexResult,
  onNavigateTab,
}) {
  const { t } = useTranslation()

  const [depsData, setDepsData] = useState(null)
  const [depsLoading, setDepsLoading] = useState(false)
  const [depsError, setDepsError] = useState(null)

  const [insightLoading, setInsightLoading] = useState(false)
  const [insightError, setInsightError] = useState(null)
  const [insight, setInsight] = useState(null)

  useEffect(() => {
    setInsight(null)
    setInsightError(null)
    setInsightLoading(false)
    if (!repository || !commitSha) {
      setDepsData(null)
      return
    }
    let active = true
    setDepsLoading(true)
    setDepsError(null)
    getRepositoryDependencies(repository, commitSha)
      .then((res) => {
        if (active) setDepsData(res)
      })
      .catch((err) => {
        if (active) setDepsError(err.message)
      })
      .finally(() => {
        if (active) setDepsLoading(false)
      })
    return () => {
      active = false
    }
  }, [repository, commitSha])

  const derived = useMemo(
    () => deriveIntelligenceFromEdges(depsData?.dependencies),
    [depsData],
  )

  const handleGenerateInsights = async () => {
    if (insightLoading || !repository) return
    setInsightLoading(true)
    setInsightError(null)
    try {
      const res = await askRepository({
        question:
          'Summarize the repository purpose, key architectural components, main entry points, and how major modules interact.',
        repository,
        commit_sha: commitSha || undefined,
        top_k: 5,
        expand_dependencies: true,
        symbol_aware: true,
        expand_context: true,
        max_dependency_hops: 1,
      })
      setInsight(res)
    } catch (err) {
      setInsightError(err.message)
    } finally {
      setInsightLoading(false)
    }
  }

  return (
    <div className="space-y-8">
      {/* Section 1: Repository at a Glance */}
      <section className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold tracking-[-0.02em] text-[#111110]">
            {t('workspace.overview.glanceTitle')}
          </h2>
          <p className="mt-1 text-sm text-[#57534E]">
            {t('workspace.overview.glanceSubtitle')}
          </p>
        </div>

        {depsLoading && (
          <p className="py-6 text-xs text-[#78716C]">
            {t('workspace.overview.loadingStructure')}
          </p>
        )}

        {depsError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{depsError}</span>
          </div>
        )}

        {!depsLoading && !depsError && (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {/* Key Directories */}
            <div className="rounded-lg border border-[#E7E5E4] bg-white p-5">
              <div className="flex items-center gap-2 text-xs font-semibold text-[#111110]">
                <FolderTree className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                <span>{t('workspace.overview.directoriesTitle')}</span>
              </div>
              {derived.directories.length === 0 ? (
                <p className="mt-3 text-xs text-[#78716C]">
                  {t('workspace.overview.noDependencyData')}
                </p>
              ) : (
                <ul className="mt-3 divide-y divide-[#E7E5E4]">
                  {derived.directories.slice(0, 8).map((d) => (
                    <li
                      key={d.dir}
                      className="flex items-center justify-between py-2 text-xs"
                    >
                      <code className="font-mono text-[#111110]">
                        {d.dir === '.' ? '(root)' : d.dir}
                      </code>
                      <span className="font-mono text-[11px] text-[#78716C]">
                        {t('workspace.overview.dirStats', {
                          files: d.fileCount,
                          internal: d.internal,
                        })}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Architecture & Central Modules */}
            <div className="rounded-lg border border-[#E7E5E4] bg-white p-5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-[#111110]">
                  <Network className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                  <span>{t('workspace.overview.centralModulesTitle')}</span>
                </div>
                <button
                  type="button"
                  onClick={() => onNavigateTab?.('dependencies')}
                  className="text-[11px] font-medium text-[#2563EB] hover:underline cursor-pointer"
                >
                  {t('workspace.overview.viewAllDependencies')}
                </button>
              </div>
              {derived.centralModules.length === 0 ? (
                <p className="mt-3 text-xs text-[#78716C]">
                  {t('workspace.overview.noInternalModules')}
                </p>
              ) : (
                <ul className="mt-3 divide-y divide-[#E7E5E4]">
                  {derived.centralModules.map((mod) => {
                    const ghUrl = buildGitHubFileUrl(repository, commitSha, mod.path)
                    return (
                      <li
                        key={mod.path}
                        className="flex items-center justify-between gap-2 py-2 text-xs"
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          <code className="truncate font-mono text-[#111110]">
                            {mod.path}
                          </code>
                          {ghUrl && (
                            <a
                              href={ghUrl}
                              target="_blank"
                              rel="noreferrer"
                              aria-label={mod.path}
                              className="shrink-0 text-[#78716C] hover:text-[#2563EB]"
                            >
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </a>
                          )}
                        </div>
                        <span className="shrink-0 font-mono text-[11px] text-[#78716C]">
                          {t('workspace.overview.moduleRelations', {
                            incoming: mod.incoming,
                            outgoing: mod.outgoing,
                          })}
                        </span>
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>

            {/* External Dependencies / Libraries */}
            <div className="rounded-lg border border-[#E7E5E4] bg-white p-5">
              <div className="flex items-center gap-2 text-xs font-semibold text-[#111110]">
                <Package className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                <span>{t('workspace.overview.externalTitle')}</span>
              </div>
              {derived.externalPackages.length === 0 ? (
                <p className="mt-3 text-xs text-[#78716C]">
                  {t('workspace.overview.noExternalPackages')}
                </p>
              ) : (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {derived.externalPackages.map((pkg) => (
                    <span
                      key={pkg.name}
                      className="inline-flex items-center gap-1 rounded border border-[#E7E5E4] bg-[#FAFAF9] px-2 py-0.5 font-mono text-[11px] text-[#111110]"
                    >
                      <span>{pkg.name}</span>
                      <span className="text-[#78716C]">({pkg.count})</span>
                    </span>
                  ))}
                </div>
              )}
            </div>

            {/* Available V1 Code Intelligence Capabilities */}
            <div className="rounded-lg border border-[#E7E5E4] bg-white p-5">
              <p className="text-xs font-semibold text-[#111110]">
                {t('workspace.overview.capabilitiesTitle')}
              </p>
              <div className="mt-3 space-y-2">
                <button
                  type="button"
                  onClick={() => onNavigateTab?.('search')}
                  className="flex w-full items-center justify-between rounded-md border border-[#E7E5E4] bg-[#FAFAF9] px-3 py-2 text-left text-xs transition-colors hover:border-[#D6D3D1] cursor-pointer"
                >
                  <span className="inline-flex items-center gap-2 font-medium text-[#111110]">
                    <Search className="h-3.5 w-3.5 text-[#2563EB]" aria-hidden="true" />
                    {t('workspace.tabs.search')}
                  </span>
                  <ChevronRight className="h-3.5 w-3.5 text-[#78716C]" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={() => onNavigateTab?.('ask')}
                  className="flex w-full items-center justify-between rounded-md border border-[#E7E5E4] bg-[#FAFAF9] px-3 py-2 text-left text-xs transition-colors hover:border-[#D6D3D1] cursor-pointer"
                >
                  <span className="inline-flex items-center gap-2 font-medium text-[#111110]">
                    <MessageSquareQuote className="h-3.5 w-3.5 text-[#2563EB]" aria-hidden="true" />
                    {t('workspace.tabs.ask')}
                  </span>
                  <ChevronRight className="h-3.5 w-3.5 text-[#78716C]" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={() => onNavigateTab?.('dependencies')}
                  className="flex w-full items-center justify-between rounded-md border border-[#E7E5E4] bg-[#FAFAF9] px-3 py-2 text-left text-xs transition-colors hover:border-[#D6D3D1] cursor-pointer"
                >
                  <span className="inline-flex items-center gap-2 font-medium text-[#111110]">
                    <Network className="h-3.5 w-3.5 text-[#2563EB]" aria-hidden="true" />
                    {t('workspace.tabs.dependencies')}
                  </span>
                  <ChevronRight className="h-3.5 w-3.5 text-[#78716C]" aria-hidden="true" />
                </button>
              </div>
              <p className="mt-3 text-[11px] text-[#78716C]">
                {t('workspace.overview.languageBreakdownNote')}
              </p>
            </div>
          </div>
        )}
      </section>

      {/* Section 2: Grounded Repository Insights (via existing RAG pipeline) */}
      <section className="rounded-lg border border-[#E7E5E4] bg-white p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex items-center gap-2 text-sm font-semibold text-[#111110]">
              <Sparkles className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
              <span>{t('workspace.overview.insightsTitle')}</span>
            </div>
            <p className="mt-1 text-xs text-[#57534E]">
              {t('workspace.overview.insightsSubtitle')}
            </p>
          </div>
          <button
            type="button"
            onClick={handleGenerateInsights}
            disabled={insightLoading}
            className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-md bg-[#2563EB] px-4 text-xs font-medium text-white transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
          >
            {insightLoading ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                <span>{t('workspace.overview.generatingInsights')}</span>
              </>
            ) : (
              <span>{t('workspace.overview.generateInsightsButton')}</span>
            )}
          </button>
        </div>

        {insightError && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-700"
          >
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{insightError}</span>
          </div>
        )}

        {insight && (
          <div className="mt-4 space-y-4 border-t border-[#E7E5E4] pt-4">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {insight.insufficient_evidence ? (
                <span className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-2 py-0.5 font-medium text-amber-800">
                  <HelpCircle className="h-3 w-3" aria-hidden="true" />
                  {t('workspace.ask.insufficientBadge')}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded border border-[#BFDBFE] bg-[#EFF6FF] px-2 py-0.5 font-medium text-[#2563EB]">
                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                  {t('workspace.ask.groundedBadge')}
                </span>
              )}
              {insight.model && (
                <code className="rounded bg-[#F5F5F4] px-1.5 py-0.5 font-mono text-[10px] text-[#57534E]">
                  {insight.model}
                </code>
              )}
            </div>

            <div className="whitespace-pre-wrap text-sm leading-relaxed text-[#111110]">
              {insight.answer}
            </div>

            {insight.citations?.length > 0 && (
              <div>
                <p className="text-[11px] font-medium text-[#78716C]">
                  {t('workspace.ask.citationsHeading')}
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {insight.citations.map((cite, idx) => {
                    const ghUrl = buildGitHubFileUrl(
                      repository,
                      commitSha,
                      cite.file_path,
                      cite.start_line,
                      cite.end_line,
                    )
                    return ghUrl ? (
                      <a
                        key={`${cite.file_path}-${cite.start_line}-${idx}`}
                        href={ghUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded border border-[#E7E5E4] bg-[#FAFAF9] px-2 py-1 font-mono text-[11px] text-[#111110] hover:border-[#2563EB] hover:text-[#2563EB]"
                      >
                        <span>
                          {cite.file_path}:{cite.start_line}-{cite.end_line}
                        </span>
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    ) : (
                      <span
                        key={`${cite.file_path}-${cite.start_line}-${idx}`}
                        className="inline-flex items-center rounded border border-[#E7E5E4] bg-[#FAFAF9] px-2 py-1 font-mono text-[11px] text-[#57534E]"
                      >
                        {cite.file_path}:{cite.start_line}-{cite.end_line}
                      </span>
                    )
                  })}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Section 3: Compact Expandable Snapshot Details */}
      <details className="group rounded-lg border border-[#E7E5E4] bg-white">
        <summary className="flex cursor-pointer list-none items-center justify-between px-5 py-3.5 text-xs font-medium text-[#57534E] hover:text-[#111110]">
          <span className="inline-flex items-center gap-1.5">
            <ChevronDown
              className="h-3.5 w-3.5 transition-transform group-open:rotate-180"
              aria-hidden="true"
            />
            <span>{t('workspace.overview.snapshotDetailsTitle')}</span>
          </span>
          <span className="font-mono text-[11px] text-[#78716C]">
            {shortSha(commitSha)}
          </span>
        </summary>
        <div className="border-t border-[#E7E5E4] px-5 py-4">
          <dl className="grid grid-cols-1 gap-x-8 gap-y-2.5 text-xs sm:grid-cols-2">
            <div className="flex justify-between gap-2">
              <dt className="text-[#78716C]">{t('workspace.overview.commitSha')}</dt>
              <dd className="truncate font-mono text-[#111110]">{commitSha || '—'}</dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[#78716C]">{t('workspace.overview.treeSha')}</dt>
              <dd className="truncate font-mono text-[#111110]">
                {snapshot?.tree_sha || indexResult?.tree_sha || '—'}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[#78716C]">{t('workspace.overview.embeddingModel')}</dt>
              <dd className="font-mono text-[#111110]">
                {snapshot?.embedding_model || indexResult?.embedding_model || '—'}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[#78716C]">{t('workspace.overview.indexedAt')}</dt>
              <dd className="text-[#111110]">
                {snapshot?.indexed_at
                  ? new Date(snapshot.indexed_at).toLocaleString()
                  : '—'}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[#78716C]">{t('workspace.overview.filesAnalyzed')}</dt>
              <dd className="font-mono text-[#111110]">
                {indexResult?.total_files_analyzed ?? (derived.sourceFileCount || '—')}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[#78716C]">{t('workspace.overview.chunksIndexed')}</dt>
              <dd className="font-mono text-[#111110]">
                {snapshot?.chunk_count ?? indexResult?.chunks_indexed ?? 0}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[#78716C]">{t('workspace.overview.dependenciesIndexed')}</dt>
              <dd className="font-mono text-[#111110]">
                {snapshot?.dependency_count ?? indexResult?.dependencies_indexed ?? 0}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[#78716C]">{t('workspace.overview.referencesIndexed')}</dt>
              <dd className="font-mono text-[#111110]">
                {snapshot?.reference_count ?? indexResult?.references_indexed ?? 0}
              </dd>
            </div>
          </dl>
        </div>
      </details>
    </div>
  )
}
