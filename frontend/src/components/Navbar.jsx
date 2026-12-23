import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { Menu, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import Logo from './Logo'
import LanguageSwitcher from './LanguageSwitcher'

export default function Navbar() {
  const { t } = useTranslation()
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  const navigate = useNavigate()

  const scrollToSection = (sectionId) => {
    setMobileOpen(false)
    if (location.pathname !== '/') {
      navigate('/')
      window.setTimeout(() => {
        const el = document.getElementById(sectionId)
        if (el) el.scrollIntoView({ behavior: 'smooth' })
      }, 60)
      return
    }
    const el = document.getElementById(sectionId)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth' })
    } else if (sectionId === 'hero') {
      window.scrollTo({ top: 0, behavior: 'smooth' })
    }
  }

  const handleAnalyzeCta = () => {
    setMobileOpen(false)
    if (location.pathname !== '/') {
      navigate('/')
      window.setTimeout(() => {
        document.getElementById('repo-url-input')?.focus()
      }, 80)
      return
    }
    const input = document.getElementById('repo-url-input')
    if (input) {
      input.scrollIntoView({ behavior: 'smooth', block: 'center' })
      window.setTimeout(() => input.focus(), 200)
    }
  }

  const navLinkClass =
    'text-sm font-medium text-[#57534E] transition-colors hover:text-[#111110] cursor-pointer'

  return (
    <header className="sticky top-0 z-40 border-b border-[#E7E5E4]/80 bg-[#FAFAF9]/90 backdrop-blur-sm">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
        {/* Left: Logo + wordmark */}
        <Link
          to="/"
          onClick={() => setMobileOpen(false)}
          className="inline-flex items-center gap-2.5 text-[#111110]"
        >
          <Logo className="h-6 w-6" />
          <span className="text-[15px] font-semibold tracking-[-0.02em]">
            RepoMind AI
          </span>
        </Link>

        {/* Center: Primary navigation */}
        <nav
          aria-label="Primary"
          className="hidden items-center gap-7 md:flex"
        >
          <button
            type="button"
            onClick={() => scrollToSection('hero')}
            className={navLinkClass}
          >
            {t('nav.home')}
          </button>
          <button
            type="button"
            onClick={() => scrollToSection('how-it-works')}
            className={navLinkClass}
          >
            {t('nav.howItWorks')}
          </button>
          <button
            type="button"
            onClick={() => scrollToSection('features')}
            className={navLinkClass}
          >
            {t('nav.features')}
          </button>
        </nav>

        {/* Right: Language switcher + CTA */}
        <div className="hidden items-center gap-3 md:flex">
          <LanguageSwitcher />
          <button
            type="button"
            onClick={handleAnalyzeCta}
            className="inline-flex items-center rounded-md bg-[#111110] px-3.5 py-2 text-xs font-medium text-white transition-colors hover:bg-[#292524] cursor-pointer"
          >
            {t('nav.cta')}
          </button>
        </div>

        {/* Mobile controls */}
        <div className="flex items-center gap-2 md:hidden">
          <LanguageSwitcher compact />
          <button
            type="button"
            onClick={() => setMobileOpen((prev) => !prev)}
            aria-expanded={mobileOpen}
            aria-label={mobileOpen ? t('nav.closeMenu') : t('nav.openMenu')}
            className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[#E7E5E4] bg-white text-[#111110] cursor-pointer"
          >
            {mobileOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {/* Mobile navigation drawer */}
      {mobileOpen && (
        <div className="border-t border-[#E7E5E4] bg-[#FAFAF9] md:hidden">
          <nav
            aria-label="Mobile"
            className="mx-auto flex max-w-6xl flex-col gap-1 px-6 py-4"
          >
            <button
              type="button"
              onClick={() => scrollToSection('hero')}
              className="rounded-md px-3 py-2.5 text-left text-sm font-medium text-[#111110] hover:bg-[#F5F5F4]"
            >
              {t('nav.home')}
            </button>
            <button
              type="button"
              onClick={() => scrollToSection('how-it-works')}
              className="rounded-md px-3 py-2.5 text-left text-sm font-medium text-[#111110] hover:bg-[#F5F5F4]"
            >
              {t('nav.howItWorks')}
            </button>
            <button
              type="button"
              onClick={() => scrollToSection('features')}
              className="rounded-md px-3 py-2.5 text-left text-sm font-medium text-[#111110] hover:bg-[#F5F5F4]"
            >
              {t('nav.features')}
            </button>
            <button
              type="button"
              onClick={handleAnalyzeCta}
              className="mt-2 inline-flex items-center justify-center rounded-md bg-[#111110] px-4 py-2.5 text-sm font-medium text-white hover:bg-[#292524]"
            >
              {t('nav.cta')}
            </button>
          </nav>
        </div>
      )}
    </header>
  )
}
