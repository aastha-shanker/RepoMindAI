import { useEffect, useMemo, useState } from 'react'
import { AlertCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { getRepositoryDependencies } from '../../services/apiClient'

export default function DependenciesTab({ repository, commitSha }) {
  const { t } = useTranslation()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [classification, setClassification] = useState('all')
  const [filterText, setFilterText] = useState('')

  useEffect(() => {
    if (!repository || !commitSha) return
    let active = true
    setLoading(true)
    setError(null)
    getRepositoryDependencies(repository, commitSha)
      .then((res) => {
        if (active) setData(res)
      })
      .catch((err) => {
        if (active) setError(err.message)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [repository, commitSha])

  const filteredEdges = useMemo(() => {
    if (!data?.dependencies) return []
    const needle = filterText.trim().toLowerCase()
    return data.dependencies.filter((edge) => {
      if (classification !== 'all' && edge.classification !== classification) {
        return false
      }
      if (!needle) return true
      return (
        edge.source_path.toLowerCase().includes(needle) ||
        (edge.module || '').toLowerCase().includes(needle) ||
        (edge.resolved_path || '').toLowerCase().includes(needle)
      )
    })
  }, [data, classification, filterText])

  if (loading) {
    return (
      <p className="py-10 text-center text-sm text-[#78716C]">
        {t('workspace.dependencies.loading')}
      </p>
    )
  }

  if (error) {
    return (
      <div
        role="alert"
        className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700"
      >
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span>{error}</span>
      </div>
    )
  }

  const summaryCards = [
    { label: t('workspace.dependencies.total'), value: data?.total_dependencies ?? 0 },
    { label: t('workspace.dependencies.internal'), value: data?.internal_dependencies ?? 0 },
    { label: t('workspace.dependencies.external'), value: data?.external_dependencies ?? 0 },
    { label: t('workspace.dependencies.unresolved'), value: data?.unresolved_dependencies ?? 0 },
  ]

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold tracking-[-0.02em] text-[#111110]">
          {t('workspace.dependencies.title')}
        </h2>
        <p className="mt-1 text-sm text-[#57534E]">
          {t('workspace.dependencies.subtitle')}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-[#E7E5E4] bg-[#E7E5E4] lg:grid-cols-4">
        {summaryCards.map((item) => (
          <div key={item.label} className="bg-white p-4">
            <p className="text-xs font-medium text-[#78716C]">{item.label}</p>
            <p className="mt-1 font-mono text-xl font-semibold text-[#111110]">
              {item.value}
            </p>
          </div>
        ))}
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="inline-flex flex-wrap gap-1 rounded-md border border-[#E7E5E4] bg-white p-1 text-xs">
          {['all', 'internal', 'external', 'unresolved'].map((type) => (
            <button
              key={type}
              type="button"
              onClick={() => setClassification(type)}
              className={`rounded px-2.5 py-1 font-medium transition-colors cursor-pointer ${
                classification === type
                  ? 'bg-[#111110] text-white'
                  : 'text-[#57534E] hover:text-[#111110]'
              }`}
            >
              {type === 'all'
                ? t('workspace.dependencies.filterAll')
                : t(`workspace.dependencies.${type}`)}
            </button>
          ))}
        </div>

        <input
          type="text"
          value={filterText}
          onChange={(e) => setFilterText(e.target.value)}
          placeholder={t('workspace.dependencies.filterPlaceholder')}
          className="h-9 w-full rounded-md border border-[#E7E5E4] bg-white px-3 text-xs text-[#111110] placeholder:text-[#A8A29E] focus:border-[#2563EB] focus:outline-none sm:w-72"
        />
      </div>

      {filteredEdges.length === 0 ? (
        <p className="rounded-lg border border-[#E7E5E4] bg-white px-6 py-8 text-center text-sm text-[#78716C]">
          {t('workspace.dependencies.empty')}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-[#E7E5E4] bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[#E7E5E4] bg-[#FAFAF9] text-[11px] font-medium text-[#78716C]">
              <tr>
                <th className="px-4 py-2.5">{t('workspace.dependencies.colSource')}</th>
                <th className="px-4 py-2.5">{t('workspace.dependencies.colModule')}</th>
                <th className="px-4 py-2.5">{t('workspace.dependencies.colTarget')}</th>
                <th className="px-4 py-2.5">{t('workspace.dependencies.colType')}</th>
                <th className="px-4 py-2.5 text-right">{t('workspace.dependencies.colLine')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E7E5E4]">
              {filteredEdges.map((edge, idx) => (
                <tr key={`${edge.source_path}-${edge.start_line}-${idx}`} className="hover:bg-[#FAFAF9]">
                  <td className="px-4 py-2.5 font-mono text-[#111110]">{edge.source_path}</td>
                  <td className="px-4 py-2.5 font-mono text-[#57534E]">
                    {edge.module || edge.import_source}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[#111110]">
                    {edge.resolved_path || '—'}
                  </td>
                  <td className="px-4 py-2.5">
                    <span
                      className={`inline-flex rounded px-1.5 py-0.5 font-mono text-[10px] font-medium ${
                        edge.classification === 'internal'
                          ? 'bg-[#EFF6FF] text-[#2563EB]'
                          : edge.classification === 'external'
                            ? 'bg-[#F5F5F4] text-[#57534E]'
                            : 'bg-amber-50 text-amber-800'
                      }`}
                    >
                      {edge.classification}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#78716C]">
                    {edge.start_line}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
