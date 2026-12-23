import { useTranslation } from 'react-i18next'

export default function LanguageSwitcher({ compact = false }) {
  const { i18n, t } = useTranslation()
  const current = i18n.language?.startsWith('ja') ? 'ja' : 'en'

  const setLanguage = (lng) => {
    if (lng !== current) {
      i18n.changeLanguage(lng)
    }
  }

  return (
    <div
      role="group"
      aria-label={t('nav.languageLabel')}
      className={`inline-flex items-center rounded-md border border-[#E7E5E4] bg-white p-0.5 text-xs font-medium ${
        compact ? 'text-[11px]' : ''
      }`}
    >
      <button
        type="button"
        onClick={() => setLanguage('en')}
        aria-pressed={current === 'en'}
        className={`rounded-[4px] px-2 py-1 transition-colors cursor-pointer ${
          current === 'en'
            ? 'bg-[#111110] text-white'
            : 'text-[#57534E] hover:text-[#111110]'
        }`}
      >
        EN
      </button>
      <button
        type="button"
        onClick={() => setLanguage('ja')}
        aria-pressed={current === 'ja'}
        className={`rounded-[4px] px-2 py-1 transition-colors cursor-pointer ${
          current === 'ja'
            ? 'bg-[#111110] text-white'
            : 'text-[#57534E] hover:text-[#111110]'
        }`}
      >
        日本語
      </button>
    </div>
  )
}
