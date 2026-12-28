import { useEffect, useRef, useState } from 'react'
import { IconCheck, IconCode, IconFile, IconHistory, IconRight, IconSafe, IconShareAlt } from '@arco-design/web-react/icon'
import { useLanguage } from './Language'
import './portalStory.css'

const chapters = [
  {
    id: 'brief', short: '提出需求', title: '先说清要交付什么',
    detail: '在对话里给出目标，选定已发布的业务场景。平台把本体版本、团队和分工写入本次运行。',
    outcome: '需求、场景版本、Agent 团队', signal: '场景已绑定',
  },
  {
    id: 'semantics', short: '对齐本体', title: '让每个 Agent 沿同一条证据链工作',
    detail: '领域专家查询原料、下游产品和企业的关系，指标专家引用同一快照核验口径。开发接手时，能追到所用的数据与依据。',
    outcome: '对象关系、指标口径、原始证据', signal: '证据已关联',
  },
  {
    id: 'replay', short: '验收回放', title: '从交付物追回每个结论',
    detail: '应用通过构建和离线浏览器验收后交付。回放保留本体查询、工具调用和产物，便于逐条复核。',
    outcome: 'Demo、源码、验收记录、链路回放', signal: '交付可回放',
  },
] as const

const evidence = [
  { label: '对象关系', role: '领域专家', segments: ['原材料', '下游产品', '经营企业'], detail: '沿已发布的关系定位候选企业，每个对象都保留可追溯的标识。' },
  { label: '指标口径', role: '指标专家', segments: ['企业主键', '103 家企业主档'], detail: '示例快照按企业主键统计。汇总结果保留参与计算的企业 ID。' },
  { label: '交付依据', role: '开发工程师', segments: ['上游工件', '企业明细', '来源记录'], detail: '开发复用上游交付物，让用户在应用中从企业明细追到原始来源。' },
] as const

const replay = [
  { role: '领域专家', verb: '查询本体路径', detail: '读取已发布快照中的对象与关系，留下查询证据。', icon: IconShareAlt },
  { role: '指标专家', verb: '核验企业统计口径', detail: '对照对象 ID 核验指标结果，保留计数依据。', icon: IconCheck },
  { role: '测试工程师', verb: '执行离线浏览器验收', detail: '核对应用中的筛选、明细和证据入口，形成验收记录。', icon: IconCode },
  { role: '平台', verb: '归档交付与回放', detail: '将 Demo、源码和事件记录关联到本次运行。', icon: IconHistory },
] as const

function readingLine(preview: HTMLElement | null) {
  const height = window.innerHeight
  if (window.innerWidth > 730 || !preview) return height * .43
  const stickyTop = Number.parseFloat(getComputedStyle(preview).top) || 0
  return Math.min(height - 16, Math.max(height * .57, stickyTop + preview.offsetHeight + 12))
}

export function PortalStory() {
  const {t} = useLanguage()
  const section = useRef<HTMLElement>(null)
  const preview = useRef<HTMLElement>(null)
  const chapterNodes = useRef<(HTMLLIElement | null)[]>([])
  const [chapter, setChapter] = useState(0)
  const [lens, setLens] = useState(0)
  const [cursor, setCursor] = useState(0)
  const activeChapter = chapters[chapter]
  const activeEvidence = evidence[lens]
  const event = replay[cursor]
  const EventIcon = event.icon

  useEffect(() => {
    let frame = 0
    const track = () => {
      frame = 0
      const positions = chapterNodes.current.map(node => node?.getBoundingClientRect().top ?? Infinity)
      const start = positions[0]
      const end = positions[positions.length - 1]
      if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return
      const line = readingLine(preview.current)
      const progress = Math.max(0, Math.min(1, (line - start) / (end - start)))
      const active = positions.filter(position => position <= line).length - 1
      section.current?.style.setProperty('--story-progress', String(progress))
      setChapter(Math.max(0, active))
    }
    const schedule = () => { if (!frame) frame = window.requestAnimationFrame(track) }
    const resize = new ResizeObserver(schedule)
    if (preview.current) resize.observe(preview.current)
    window.addEventListener('scroll', schedule, { passive: true })
    window.addEventListener('resize', schedule)
    track()
    return () => {
      window.cancelAnimationFrame(frame)
      resize.disconnect()
      window.removeEventListener('scroll', schedule)
      window.removeEventListener('resize', schedule)
    }
  }, [])

  const showChapter = (index: number) => {
    const node = chapterNodes.current[index]
    if (!node) return
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    window.scrollTo({
      top: window.scrollY + node.getBoundingClientRect().top - readingLine(preview.current) + 12,
      behavior: reduced ? 'auto' : 'smooth',
    })
  }

  return <section ref={section} className="portal-workflow portal-story" id="portal-workflow" aria-labelledby="portal-story-title">
    <div className="portal-wrap">
      <div className="portal-section-heading portal-story-heading">
        <h2 id="portal-story-title">{t('从需求到可验证的应用')}</h2>
        <p>{t('跟随一次顺丁橡胶分析，看不同角色怎样沿同一份本体快照完成交接。')}</p>
      </div>
      <div className="portal-story-grid">
        <section ref={preview} className="portal-story-preview" aria-label={t('协作流程演示')}>
          <header className="portal-story-preview-head">
            <div><span className="portal-story-header-mark"><IconHistory aria-hidden="true"/></span><strong>{t('顺丁橡胶涨价影响分析')}</strong></div>
            <small><span aria-hidden="true"/>{t('流程演示')}</small>
          </header>
          <nav className="portal-story-nav" aria-label={t('协作演示步骤')}>
            {chapters.map((item, index) => <button key={item.id} type="button" onClick={() => showChapter(index)}
              aria-controls="portal-workflow-stage" aria-current={chapter === index ? 'step' : undefined}>
              <span aria-hidden="true">0{index + 1}</span>{t(item.short)}
            </button>)}
          </nav>
          <div className="portal-story-progress" aria-hidden="true"><span/></div>
          <div className="portal-story-body" id="portal-workflow-stage" role="region" aria-label={t(activeChapter.short)} key={activeChapter.id}>
            {chapter === 0 && <>
              <div className="portal-story-bubble"><span>{t('你')}</span><p>{t('顺丁橡胶涨价会影响哪些下游企业？请给出关系路径和证据。')}</p></div>
              <div className="portal-story-response"><span className="portal-story-card-mark"><IconFile aria-hidden="true"/></span><div>
                <strong>{t('需求已绑定顺丁橡胶场景')}</strong><p>{t('发布快照锁定对象、关系与指标。团队按同一版本执行。')}</p>
              </div></div>
            </>}
            {chapter === 1 && <>
              <div className="portal-story-evidence" role="group" aria-label={t('查看交接依据')}>
                {evidence.map((item, index) => <button key={item.label} type="button" aria-pressed={lens === index} onClick={() => setLens(index)}>{t(item.label)}</button>)}
              </div>
              <div className="portal-story-evidence-note" aria-live="polite">
                <div className="portal-story-lens"><IconShareAlt aria-hidden="true"/><span>{t(activeEvidence.role)}</span></div>
                <ol className="portal-story-path" aria-label={t(activeEvidence.label)}>
                  {activeEvidence.segments.map((segment, index) => <li key={segment}>
                    {index > 0 && <IconRight aria-hidden="true"/>}<strong>{t(segment)}</strong>
                  </li>)}
                </ol>
                <p>{t(activeEvidence.detail)}</p>
              </div>
            </>}
            {chapter === chapters.length - 1 && <>
              <div className="portal-story-replay" aria-live="polite">
                <span className="portal-story-card-mark"><EventIcon aria-hidden="true"/></span>
                <div><span>{t(event.role)}</span><strong>{t(event.verb)}</strong><p>{t(event.detail)}</p></div>
              </div>
              <label className="portal-story-slider"><span>{t('回放进度')}</span>
                <input type="range" min={0} max={replay.length - 1} value={cursor} aria-label={t('回放进度')}
                  aria-valuetext={t(event.verb)} onChange={event => setCursor(Number(event.target.value))}/>
                <output>{cursor + 1} / {replay.length}</output>
              </label>
            </>}
          </div>
          <footer className="portal-story-status"><span><IconSafe aria-hidden="true"/>{t('同一场景快照')}</span><span><IconCheck aria-hidden="true"/>{t(activeChapter.signal)}</span></footer>
        </section>
        <ol className="portal-story-chapters">
          {chapters.map((item, index) => <li key={item.id}
            ref={node => { chapterNodes.current[index] = node }}
            className={chapter === index ? 'is-current' : ''}>
            <span className="portal-story-number">{String(index + 1).padStart(2, '0')}</span>
            <div><h3>{t(item.title)}</h3><p>{t(item.detail)}</p><small>{t(item.outcome)}</small></div>
          </li>)}
        </ol>
      </div>
    </div>
  </section>
}
