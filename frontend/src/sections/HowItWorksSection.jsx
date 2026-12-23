import { useTranslation } from 'react-i18next'

const STEP_KEYS = ['ingest', 'understand', 'retrieve', 'explain']

export default function HowItWorksSection() {
  const { t } = useTranslation()

  return (
    <section
      id="how-it-works"
      className="border-b border-[#E7E5E4] bg-white py-20 lg:py-24"
    >
      <div className="mx-auto max-w-6xl px-6">
        <div className="max-w-2xl">
          <p className="font-mono text-[11px] font-medium tracking-[0.14em] text-[#2563EB]">
            {t('howItWorks.eyebrow')}
          </p>
          <h2 className="mt-3 text-2xl font-semibold tracking-[-0.025em] text-[#111110] sm:text-3xl">
            {t('howItWorks.title')}
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-[#57534E] sm:text-[15px]">
            {t('howItWorks.subtitle')}
          </p>
        </div>

        <ol className="mt-12 grid grid-cols-1 gap-px overflow-hidden rounded-lg border border-[#E7E5E4] bg-[#E7E5E4] sm:grid-cols-2 lg:grid-cols-4">
          {STEP_KEYS.map((key) => (
            <li key={key} className="flex flex-col bg-[#FAFAF9] p-6">
              <span className="font-mono text-xs font-medium text-[#2563EB]">
                {t(`howItWorks.steps.${key}.number`)}
              </span>
              <h3 className="mt-4 text-base font-semibold tracking-[-0.015em] text-[#111110]">
                {t(`howItWorks.steps.${key}.title`)}
              </h3>
              <p className="mt-2 text-sm leading-relaxed text-[#57534E]">
                {t(`howItWorks.steps.${key}.description`)}
              </p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}
