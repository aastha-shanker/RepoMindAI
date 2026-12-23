import {
  Search,
  MessageSquareQuote,
  Network,
  Braces,
  Expand,
  FileCode2,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'

const FEATURE_ITEMS = [
  { key: 'semanticSearch', Icon: Search },
  { key: 'groundedQa', Icon: MessageSquareQuote },
  { key: 'dependencyIntelligence', Icon: Network },
  { key: 'symbolAware', Icon: Braces },
  { key: 'contextExpansion', Icon: Expand },
  { key: 'sourceCitations', Icon: FileCode2 },
]

export default function FeaturesSection() {
  const { t } = useTranslation()

  return (
    <section id="features" className="bg-[#FAFAF9] py-20 lg:py-24">
      <div className="mx-auto max-w-6xl px-6">
        <div className="max-w-2xl">
          <p className="font-mono text-[11px] font-medium tracking-[0.14em] text-[#2563EB]">
            {t('features.eyebrow')}
          </p>
          <h2 className="mt-3 text-2xl font-semibold tracking-[-0.025em] text-[#111110] sm:text-3xl">
            {t('features.title')}
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-[#57534E] sm:text-[15px]">
            {t('features.subtitle')}
          </p>
        </div>

        <div className="mt-12 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURE_ITEMS.map(({ key, Icon }) => (
            <article
              key={key}
              className="group rounded-lg border border-[#E7E5E4] bg-white p-5 transition-colors hover:border-[#D6D3D1]"
            >
              <div className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-[#E7E5E4] bg-[#FAFAF9] text-[#111110] transition-colors group-hover:border-[#BFDBFE] group-hover:text-[#2563EB]">
                <Icon className="h-4 w-4" aria-hidden="true" />
              </div>
              <h3 className="mt-4 text-sm font-semibold tracking-[-0.01em] text-[#111110]">
                {t(`features.items.${key}.title`)}
              </h3>
              <p className="mt-1.5 text-[13px] leading-relaxed text-[#57534E]">
                {t(`features.items.${key}.description`)}
              </p>
            </article>
          ))}
        </div>
      </div>
    </section>
  )
}
