import { useEffect, useState } from 'react'
import { Send, ExternalLink, AlertCircle, CheckCircle2, HelpCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { askRepository } from '../../services/apiClient'
import { buildGitHubFileUrl, clampTopK } from '../../services/formatters'

export default function AskTab({ repository, commitSha }) {
  const { t } = useTranslation()
  const [question, setQuestion] = useState('')
  const [topK, setTopK] = useState(5)
  const [expandDependencies, setExpandDependencies] = useState(true)
  const [symbolAware, setSymbolAware] = useState(true)
  const [expandContext, setExpandContext] = useState(true)
  const [maxHops, setMaxHops] = useState(1)

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [response, setResponse] = useState(null)

  useEffect(() => {
    setResponse(null)
    setError(null)
    setLoading(false)
  }, [repository, commitSha])

  const handleSubmit = async (event) => {
    event.preventDefault()
    if (!question.trim() || loading) return
    const safeTopK = clampTopK(topK, 5)
    setTopK(safeTopK)
    setLoading(true)
    setError(null)
    try {
      const data = await askRepository({
        question: question.trim(),
        repository,
        commit_sha: commitSha || undefined,
        top_k: safeTopK,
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
          {t('workspace.ask.title')}
        </h2>
        <p className="mt-1 text-sm text-[#57534E]">
          {t('workspace.ask.subtitle')}
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-lg border border-[#E7E5E4] bg-white p-5"
      >
        <textarea
          rows={3}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={t('workspace.ask.placeholder')}
          className="w-full resize-y rounded-md border border-[#D6D3D1] bg-[#FAFAF9] p-3 text-sm text-[#111110] placeholder:text-[#A8A29E] focus:border-[#2563EB] focus:bg-white focus:outline-none"
        />

        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-4 text-xs text-[#57534E]">
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={expandDependencies}
                onChange={(e) => setExpandDependencies(e.target.checked)}
                className="accent-[#2563EB]"
              />
              <span>{t('workspace.ask.expandDependencies')}</span>
            </label>
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={symbolAware}
                onChange={(e) => setSymbolAware(e.target.checked)}
                className="accent-[#2563EB]"
              />
              <span>{t('workspace.ask.symbolAware')}</span>
            </label>
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={expandContext}
                onChange={(e) => setExpandContext(e.target.checked)}
                className="accent-[#2563EB]"
              />
              <span>{t('workspace.ask.expandContext')}</span>
            </label>
            <label className="inline-flex items-center gap-1.5">
              <span>{t('workspace.ask.topK')}</span>
              <input
                type="number"
                min={1}
                max={20}
                value={topK}
                onChange={(e) => setTopK(e.target.value)}
                onBlur={() => setTopK(clampTopK(topK, 5))}
                className="h-7 w-14 rounded border border-[#E7E5E4] bg-[#FAFAF9] px-2 font-mono text-xs text-[#111110]"
              />
            </label>
            <label className="inline-flex items-center gap-1.5">
              <span>{t('workspace.ask.maxHops')}</span>
              <select
                value={maxHops}
                onChange={(e) => setMaxHops(e.target.value)}
                className="h-7 rounded border border-[#E7E5E4] bg-[#FAFAF9] px-1.5 font-mono text-xs text-[#111110]"
              >
                <option value={0}>0</option>
                <option value={1}>1</option>
                <option value={2}>2</option>
              </select>
            </label>
          </div>

          <button
            type="submit"
            disabled={loading || !question.trim()}
            className="inline-flex h-9 items-center gap-1.5 rounded-md bg-[#2563EB] px-4 text-sm font-medium text-white transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            <span>
              {loading ? t('workspace.ask.thinking') : t('workspace.ask.submit')}
            </span>
          </button>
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
          {t('workspace.ask.emptyPrompt')}
        </p>
      )}

      {response && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          {/* Answer panel */}
          <div className="rounded-lg border border-[#E7E5E4] bg-white p-6 lg:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E7E5E4] pb-3">
              <h3 className="text-sm font-semibold text-[#111110]">
                {t('workspace.ask.answerHeading')}
              </h3>
              <div className="flex items-center gap-2 text-xs">
                {response.insufficient_evidence ? (
                  <span className="inline-flex items-center gap-1 rounded bg-amber-50 px-2 py-0.5 font-medium text-amber-800 border border-amber-200">
                    <HelpCircle className="h-3 w-3" aria-hidden="true" />
                    {t('workspace.ask.insufficientBadge')}
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded bg-[#EFF6FF] px-2 py-0.5 font-medium text-[#2563EB] border border-[#BFDBFE]">
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                    {t('workspace.ask.groundedBadge')}
                  </span>
                )}
                <span className="text-[#78716C]">
                  {t('workspace.ask.chunksUsed', { count: response.chunks_used })}
                </span>
                {response.model && (
                  <code className="rounded bg-[#F5F5F4] px-1.5 py-0.5 font-mono text-[10px] text-[#57534E]">
                    {response.model}
                  </code>
                )}
              </div>
            </div>
            <div className="mt-4 whitespace-pre-wrap text-sm leading-relaxed text-[#111110]">
              {response.answer}
            </div>
          </div>

          {/* Citations panel */}
          <aside className="rounded-lg border border-[#E7E5E4] bg-[#FAFAF9] p-5">
            <h3 className="text-sm font-semibold text-[#111110]">
              {t('workspace.ask.citationsHeading')}
            </h3>
            {response.citations.length === 0 ? (
              <p className="mt-3 text-xs text-[#78716C]">
                {t('workspace.ask.noCitations')}
              </p>
            ) : (
              <ul className="mt-3 space-y-2.5">
                {response.citations.map((cite, idx) => {
                  const ghUrl = buildGitHubFileUrl(
                    repository,
                    commitSha,
                    cite.file_path,
                    cite.start_line,
                    cite.end_line,
                  )
                  return (
                    <li
                      key={`${cite.file_path}-${cite.start_line}-${idx}`}
                      className="rounded-md border border-[#E7E5E4] bg-white p-3 text-xs"
                    >
                      <code className="block break-all font-mono font-medium text-[#111110]">
                        {cite.file_path}:{cite.start_line}-{cite.end_line}
                      </code>
                      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-[#78716C]">
                        {cite.symbol_name && (
                          <span className="font-mono text-[#111110]">
                            {cite.symbol_name}
                          </span>
                        )}
                        {cite.relation_type && (
                          <span className="rounded bg-[#EFF6FF] px-1.5 py-0.5 font-mono text-[10px] text-[#2563EB]">
                            {cite.relation_type}
                          </span>
                        )}
                        <span className="font-mono">
                          {cite.score.toFixed(3)}
                        </span>
                      </div>
                      {ghUrl && (
                        <a
                          href={ghUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-[#2563EB] hover:underline"
                        >
                          <span>{t('workspace.ask.openSource')}</span>
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </a>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </aside>
        </div>
      )}
    </div>
  )
}
