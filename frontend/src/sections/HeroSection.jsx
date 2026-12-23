import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, AlertCircle, Loader2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import NetworkVisual from '../components/NetworkVisual'
import { validateGitHubRepoUrl } from '../services/urlValidator'
import { indexRepository } from '../services/apiClient'

export default function HeroSection() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [url, setUrl] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState(null)

  const handleSubmit = async (event) => {
    event.preventDefault()
    if (submitting) return

    const validation = validateGitHubRepoUrl(url)
    if (!validation.valid) {
      setError({ message: t('hero.validationError'), retryAfter: null })
      return
    }

    setSubmitting(true)
    setError(null)
    try {
      const result = await indexRepository(url.trim())
      const [owner, repo] = result.repository.split('/')
      navigate(
        `/workspace/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}?commit=${encodeURIComponent(result.commit_sha)}`,
        { state: { indexResult: result } },
      )
    } catch (err) {
      setError({
        message: err.message,
        retryAfter: err.retryAfter || null,
      })
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section
      id="hero"
      className="relative overflow-hidden border-b border-[#E7E5E4] bg-[#FAFAF9]"
    >
      <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-10 px-6 pb-20 pt-16 lg:grid-cols-12 lg:gap-6 lg:pb-24 lg:pt-20">
        {/* Left copy + input */}
        <div className="relative z-10 lg:col-span-6">
          <p className="font-mono text-[11px] font-medium tracking-[0.14em] text-[#2563EB]">
            {t('hero.eyebrow')}
          </p>

          <h1 className="mt-5 text-[2.35rem] font-semibold leading-[1.08] tracking-[-0.035em] text-[#111110] sm:text-[3rem] lg:text-[3.25rem]">
            {t('hero.titleLine1')}
            <br />
            <span className="text-[#57534E]">{t('hero.titleLine2')}</span>
          </h1>

          <p className="mt-5 max-w-lg text-[15px] leading-relaxed text-[#57534E] sm:text-base">
            {t('hero.subtitle')}
          </p>

          <form
            onSubmit={handleSubmit}
            noValidate
            className="mt-8 max-w-xl"
          >
            <label htmlFor="repo-url-input" className="sr-only">
              {t('hero.inputLabel')}
            </label>
            <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
              <input
                id="repo-url-input"
                type="url"
                value={url}
                disabled={submitting}
                onChange={(e) => {
                  setUrl(e.target.value)
                  if (error) setError(null)
                }}
                placeholder={t('hero.inputPlaceholder')}
                autoComplete="off"
                spellCheck="false"
                aria-invalid={Boolean(error)}
                className="h-11 flex-1 rounded-md border border-[#D6D3D1] bg-white px-3.5 font-mono text-[13px] text-[#111110] placeholder:text-[#A8A29E] transition-colors focus:border-[#2563EB] focus:outline-none disabled:opacity-60"
              />
              <button
                type="submit"
                disabled={submitting}
                className="inline-flex h-11 shrink-0 items-center justify-center gap-1.5 rounded-md bg-[#2563EB] px-5 text-sm font-medium text-white transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:opacity-70 cursor-pointer"
              >
                {submitting ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    <span>{t('hero.indexing')}</span>
                  </>
                ) : (
                  <>
                    <span>{t('hero.cta')}</span>
                    <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </>
                )}
              </button>
            </div>

            <p className="mt-2.5 text-xs text-[#78716C]">
              {submitting ? t('hero.indexingHint') : t('hero.note')}
            </p>

            {error && (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-md border border-red-200 bg-red-50/80 px-3 py-2 text-xs text-red-700"
              >
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <div>
                  <p>{error.message}</p>
                  {error.retryAfter && (
                    <p className="mt-0.5 font-medium">
                      {t('hero.retryAfter', { seconds: error.retryAfter })}
                    </p>
                  )}
                </div>
              </div>
            )}
          </form>
        </div>

        {/* Right abstract dotted network visualization */}
        <div className="flex justify-center lg:col-span-6 lg:justify-end">
          <NetworkVisual ariaLabel={t('hero.visualLabel')} />
        </div>
      </div>
    </section>
  )
}
