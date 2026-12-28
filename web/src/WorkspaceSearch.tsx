import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { IconApps, IconClose, IconHistory, IconRight, IconSearch } from '@arco-design/web-react/icon'
import type { Run, Scene } from './api'
import { useLanguage } from './Language'
import type { Message } from './locale'

type Destination = { href: string; title: string; detail: string; group: Message }

export function WorkspaceSearch({ pages, scenes, runs, onClose, onSelect }: {
  pages: { id: string; label: string }[]
  scenes: Scene[]
  runs: Run[]
  onClose: () => void
  onSelect: (href: string) => void
}) {
  const {t} = useLanguage()
  const dialog = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState('')
  const [cursor, setCursor] = useState(0)
  const destinations: Destination[] = [
    ...pages.map<Destination>(page => ({ href: '#' + page.id, title: page.label, detail: '', group: '工作台' })),
    ...scenes.filter(scene => scene.revision).map<Destination>(scene => ({
      href: '#workspace?scene=' + encodeURIComponent(scene.id), title: scene.name, detail: scene.summary, group: '场景',
    })),
    ...runs.map<Destination>(run => ({
      href: '#workspace/' + encodeURIComponent(run.id), title: run.iteration || run.requirement || run.id,
      detail: scenes.find(scene => scene.id === run.scene_id)?.name ?? run.scene_id, group: '协作记录',
    })),
  ]
  const terms = query.trim().toLocaleLowerCase().split(/\s+/)
  const results = destinations.filter(item => terms.every(term =>
    [item.title, item.detail, t(item.group), item.href].join(' ').toLocaleLowerCase().includes(term)))
  const active = Math.max(0, Math.min(cursor, results.length - 1))

  useLayoutEffect(() => {
    const element = dialog.current
    const opener = document.activeElement
    element?.showModal()
    input.current?.focus()
    return () => {
      element?.close()
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true })
    }
  }, [])

  useEffect(() => {
    dialog.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' })
  }, [active, query])

  function navigate(index: number) {
    const result = results[index]
    if (!result) return
    onSelect(result.href)
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return
    if (event.key === 'Enter') { event.preventDefault(); navigate(active); return }
    if (!results.length || !['ArrowDown', 'ArrowUp'].includes(event.key)) return
    event.preventDefault()
    setCursor((active + (event.key === 'ArrowDown' ? 1 : -1) + results.length) % results.length)
  }

  return <dialog ref={dialog} className="swarm-search-dialog" aria-label={t('快速跳转')}
    onCancel={event => { event.preventDefault(); onClose() }} onClick={event => {
      if (event.target === event.currentTarget) {
        const box = event.currentTarget.getBoundingClientRect()
        if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) onClose()
      }
    }}>
    <div className="swarm-search-input">
      <IconSearch aria-hidden="true"/>
      <input ref={input} role="combobox" aria-label={t('搜索工作台')} aria-controls="swarm-search-results"
        aria-expanded="true" aria-autocomplete="list" autoComplete="off" placeholder={t('搜索页面、业务场景或协作记录…')}
        aria-activedescendant={results.length ? 'swarm-result-' + active : undefined}
        value={query} onChange={event => { setQuery(event.target.value); setCursor(0) }} onKeyDown={handleKey}/>
      <button type="button" aria-label={t('关闭搜索')} onClick={onClose}><IconClose/></button>
    </div>
    <div className="swarm-search-results" role="listbox" id="swarm-search-results" aria-label={t('搜索结果')}>
      {results.map((item, index) => <div key={item.href} role="option" id={'swarm-result-' + index}
        aria-selected={index === active} className="swarm-search-result"
        onMouseDown={event => event.preventDefault()} onClick={() => navigate(index)}>
        {item.group === '协作记录' ? <IconHistory aria-hidden="true"/> : item.group === '场景' ? <IconApps aria-hidden="true"/> : <IconRight aria-hidden="true"/>}
        <span><strong>{item.title}</strong>{item.detail && <small>{item.detail}</small>}</span><em>{t(item.group)}</em>
      </div>)}
    </div>
    {!results.length && <p className="swarm-search-empty" role="status">{t('没有匹配的结果，试试场景名或需求关键词。')}</p>}
    <footer><span><kbd>↑</kbd><kbd>↓</kbd> {t('选择')}</span><span><kbd>Enter</kbd> {t('打开')}</span><span><kbd>Esc</kbd> {t('关闭')}</span></footer>
  </dialog>
}
