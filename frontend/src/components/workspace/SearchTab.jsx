import { useEffect, useState } from 'react'
import { Search, ExternalLink, AlertCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { searchCode } from '../../services/apiClient'
import { buildGitHubFileUrl, clampTopK } from '../../services/formatters'

export default function SearchTab({ repository, commitSha }) {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [topK, setTopK] = useState(5)
  const [language, setLanguage] = useState('')
  const [symbolName, setSymbolName] = useState('')
  const [filePath, setFilePath] = useState('')
  const [expandDependencies, setExpandDependencies] = useState(true)
  const [symbolAware, setSymbolAware] = useState(true)
  const [expandContext, setExpandContext] = useState(false)
  const [maxHops, setMaxHops] = useState(1)

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [response, setResponse] = useState(null)

  useEffect(() => {
    setResponse(null)
    setError(null)
    setLoading(false)
  }, [repository, commitSha])

  const handleSearch = async (event) => {
    event.preventDefault()
    if (!query.trim() || loading) return
    const safeTopK = clampTopK(topK, 5)
    setTopK(safeTopK)
    setLoading(true)
    setError(null)
    try {
      const data = await searchCode({
        query: query.trim(),
        repository,
        commit_sha: commitSha || undefined,
        top_k: safeTopK,
        language: language.trim() || undefined,
        symbol_name: symbolName.trim() || undefined,
        file_path: filePath.trim() || undefined,
        expand_dependencies: expandDependencies,
        symbol_aware: symbolAware,
        expand_context: expandContext,
        max_dependency_hops: Number(maxHops),
      })
      setResponse(data)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold tracking-[-0.02em] text-[#111110]">
          {t('workspace.search.title')}
        </h2>
        <p className="mt-1 text-sm text-[#57534E]">
          {t('workspace.search.subtitle')}
        </p>
      </div>

      <form
        onSubmit={handleSearch}
        className="space-y-4 rounded-lg border border-[#E7E5E4] bg-white p-5"
      >
        <div className="flex flex-col gap-2.5 sm:flex-row">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('workspace.search.queryPlaceholder')}
            className="h-10 flex-1 rounded-md border border-[#D6D3D1] bg-[#FAFAF9] px-3 text-sm text-[#111110] placeholder:text-[#A8A29E] focus:border-[#2563EB] focus:bg-white focus:outline-none"
          />
          <button
            type="submit"
            disabled={loading || !query.trim()}
            className="inline-flex h-10 items-center justify-center gap-1.5 rounded-md bg-[#2563EB] px-4 text-sm font-medium text-white transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
          >
            <Search className="h-4 w-4" aria-hidden="true" />
            <span>
              {loading ? t('workspace.search.searching') : t('workspace.search.submit')}
            </span>
          </button>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="flex flex-col gap-1 text-xs text-[#57534E]">
            <span>{t('workspace.search.language')}</span>
            <input
              type="text"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              placeholder={t('workspace.search.languagePlaceholder')}
              className="h-8 rounded-md border border-[#E7E5E4] bg-[#FAFAF9] px-2.5 font-mono text-xs text-[#111110] focus:border-[#2563EB] focus:bg-white focus:outline-none"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-[#57534E]">
            <span>{t('workspace.search.symbolName')}</span>
            <input
              type="text"
              value={symbolName}
              onChange={(e) => setSymbolName(e.target.value)}
              placeholder={t('workspace.search.symbolPlaceholder')}
              className="h-8 rounded-md border border-[#E7E5E4] bg-[#FAFAF9] px-2.5 font-mono text-xs text-[#111110] focus:border-[#2563EB] focus:bg-white focus:outline-none"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-[#57534E]">
            <span>{t('workspace.search.filePath')}</span>
            <input
              type="text"
              value={filePath}
              onChange={(e) => setFilePath(e.target.value)}
              placeholder={t('workspace.search.filePathPlaceholder')}
              className="h-8 rounded-md border border-[#E7E5E4] bg-[#FAFAF9] px-2.5 font-mono text-xs text-[#111110] focus:border-[#2563EB] focus:bg-white focus:outline-none"
            />
          </label>
          <div className="grid grid-cols-2 gap-2">
            <label className="flex flex-col gap-1 text-xs text-[#57534E]">
              <span>{t('workspace.search.topK')}</span>
              <input
                type="number"
                min={1}
                max={20}
                value={topK}
                onChange={(e) => setTopK(e.target.value)}
                onBlur={() => setTopK(clampTopK(topK, 5))}
                className="h-8 rounded-md border border-[#E7E5E4] bg-[#FAFAF9] px-2.5 font-mono text-xs text-[#111110] focus:border-[#2563EB] focus:bg-white focus:outline-none"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-[#57534E]">
              <span>{t('workspace.search.maxHops')}</span>
              <select
                value={maxHops}
                onChange={(e) => setMaxHops(e.target.value)}
                className="h-8 rounded-md border border-[#E7E5E4] bg-[#FAFAF9] px-2 font-mono text-xs text-[#111110] focus:border-[#2563EB] focus:bg-white focus:outline-none"
              >
                <option value={0}>0</option>
                <option value={1}>1</option>
                <option value={2}>2</option>
              </select>
            </label>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-5 pt-1 text-xs text-[#57534E]">
          <label className="inline-flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={expandDependencies}
              onChange={(e) => setExpandDependencies(e.target.checked)}
              className="accent-[#2563EB]"
            />
            <span>{t('workspace.search.expandDependencies')}</span>
          </label>
          <label className="inline-flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={symbolAware}
              onChange={(e) => setSymbolAware(e.target.checked)}
              className="accent-[#2563EB]"
            />
            <span>{t('workspace.search.symbolAware')}</span>
          </label>
          <label className="inline-flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={expandContext}
              onChange={(e) => setExpandContext(e.target.checked)}
              className="accent-[#2563EB]"
            />
            <span>{t('workspace.search.expandContext')}</span>
          </label>
        </div>
      </form>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {!response && !error && (
        <p className="rounded-lg border border-dashed border-[#D6D3D1] px-6 py-10 text-center text-sm text-[#78716C]">
          {t('workspace.search.emptyPrompt')}
        </p>
      )}

      {response && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 text-xs text-[#57534E]">
            <span>
              {t('workspace.search.searchedCount', {
                count: response.total_chunks_searched,
              })}
            </span>
            {response.expanded_chunks > 0 && (
              <span className="rounded bg-[#EFF6FF] px-2 py-0.5 font-medium text-[#2563EB]">
                {t('workspace.search.expandedCount', {
                  count: response.expanded_chunks,
                })}
              </span>
            )}
            {response.matched_symbols?.length > 0 && (
              <span>
                {t('workspace.search.matchedSymbols')}:{' '}
                <code className="font-mono text-[#111110]">
                  {response.matched_symbols.join(', ')}
                </code>
              </span>
            )}
          </div>

          {response.results.length === 0 ? (
            <p className="rounded-lg border border-[#E7E5E4] bg-white px-6 py-8 text-center text-sm text-[#78716C]">
              {response.message || t('workspace.search.noResults')}
            </p>
          ) : (
            <div className="space-y-3">
              {response.results.map((hit) => {
                const ghUrl = buildGitHubFileUrl(
                  hit.repository,
                  hit.commit_sha || commitSha,
                  hit.file_path,
                  hit.start_line,
                  hit.end_line,
                )
                return (
                  <article
                    key={hit.chunk_id}
                    className="overflow-hidden rounded-lg border border-[#E7E5E4] bg-white"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E7E5E4] bg-[#FAFAF9] px-4 py-2.5 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <code className="font-mono font-medium text-[#111110]">
                          {hit.file_path}
                        </code>
                        <span className="text-[#78716C]">
                          {t('workspace.search.lines', {
                            start: hit.start_line,
                            end: hit.end_line,
                          })}
                        </span>
                        {hit.symbol_name && (
                          <span className="rounded bg-[#F5F5F4] px-1.5 py-0.5 font-mono text-[11px] text-[#111110]">
                            {hit.symbol_name}
                          </span>
                        )}
                        {hit.retrieval_source && hit.retrieval_source !== 'semantic' && (
                          <span className="rounded bg-[#EFF6FF] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#2563EB]">
                            {hit.relation_type || hit.retrieval_source}
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="font-mono text-[#78716C]">
                          {t('workspace.search.score')}: {hit.score.toFixed(3)}
                        </span>
                        {ghUrl && (
                          <a
                            href={ghUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-[#2563EB] hover:underline"
                          >
                            <span>{t('workspace.search.openSource')}</span>
                            <ExternalLink className="h-3 w-3" aria-hidden="true" />
                          </a>
                        )}
                      </div>
                    </div>
                    <pre className="max-h-72 overflow-auto p-4 font-mono text-xs leading-relaxed text-[#111110]">
                      <code>{hit.content}</code>
                    </pre>
                  </article>
                )
              })}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
