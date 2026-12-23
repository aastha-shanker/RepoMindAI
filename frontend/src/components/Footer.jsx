import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import Logo from './Logo'
import LanguageSwitcher from './LanguageSwitcher'
import { APP_LINKS } from '../config/links'

export default function Footer() {
  const { t } = useTranslation()
  const year = new Date().getFullYear()

  return (
    <footer className="border-t border-[#E7E5E4] bg-[#FAFAF9]">
      <div className="mx-auto flex max-w-6xl flex-col gap-8 px-6 py-12 md:flex-row md:items-center md:justify-between">
        <div className="flex flex-col gap-2">
          <Link to="/" className="inline-flex items-center gap-2 text-[#111110]">
            <Logo className="h-5 w-5" />
            <span className="text-sm font-semibold tracking-[-0.02em]">
              RepoMind AI
            </span>
          </Link>
          <p className="text-xs text-[#78716C]">{t('footer.tagline')}</p>
        </div>

        <div className="flex flex-wrap items-center gap-6 text-xs font-medium text-[#57534E]">
          {APP_LINKS.githubUrl ? (
            <a
              href={APP_LINKS.githubUrl}
              target="_blank"
              rel="noreferrer"
              className="transition-colors hover:text-[#111110]"
            >
              {t('footer.github')}
            </a>
          ) : (
            <span
              className="text-[#A8A29E]"
              title={t('footer.githubPlaceholder')}
            >
              {t('footer.github')}
            </span>
          )}
          <LanguageSwitcher compact />
        </div>
      </div>

      <div className="border-t border-[#E7E5E4]/70">
        <div className="mx-auto max-w-6xl px-6 py-4 text-xs text-[#78716C]">
          {t('footer.copyright', { year })}
        </div>
      </div>
    </footer>
  )
}
