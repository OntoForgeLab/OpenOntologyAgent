import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { IconLanguage } from '@arco-design/web-react/icon'
import { readLocale, saveLocale, translate, type Locale, type Message } from './locale'
import './language.css'

const Language = createContext<{locale: Locale; change: (next: Locale) => void}>({
  locale: 'zh-CN', change: () => {},
})

export function LanguageProvider({children}: {children: ReactNode}) {
  const [locale, setLocale] = useState(readLocale)
  useEffect(() => {
    document.documentElement.lang = locale
    return () => { document.documentElement.lang = 'zh-CN' }
  }, [locale])
  function change(next: Locale) {
    setLocale(next)
    saveLocale(next)
  }
  return <Language.Provider value={{locale, change}}>{children}</Language.Provider>
}

export function useLanguage() {
  const {locale} = useContext(Language)
  const t = useCallback((label: Message) => translate(locale, label), [locale])
  return {locale, en: locale === 'en', t}
}

export function LanguageSwitch() {
  const {locale, change} = useContext(Language)
  const target = locale === 'en' ? 'zh-CN' : 'en'
  return <button type="button" className="language-switch" lang={target}
    onClick={() => change(target)} aria-label={target === 'en' ? 'Switch to English' : '切换到中文'}>
    <IconLanguage aria-hidden="true"/>{target === 'en' ? 'English' : '中文'}
  </button>
}
