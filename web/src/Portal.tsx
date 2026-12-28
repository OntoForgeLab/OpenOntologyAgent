import { useEffect, useRef, useState } from 'react'
import {
  IconApps, IconCheck, IconClose, IconCode, IconDashboard, IconDown, IconHistory,
  IconMenuFold, IconRight, IconSafe, IconShareAlt, IconStorage, IconThunderbolt,
} from '@arco-design/web-react/icon'
import { LanguageSwitch, useLanguage } from './Language'
import './portal.css'
import { PortalStory } from './PortalStory'

const roles = [
  {
    id: 'domain', name: '领域专家', icon: IconShareAlt, active: ['material', 'product', 'company'],
    label: '关系路径', headline: '从原料追到下游企业',
    detail: '以顺丁橡胶为起点查询一跳下游产品，再沿经营关系定位候选企业。',
  },
  {
    id: 'metrics', name: '指标专家', icon: IconDashboard, active: ['company', 'metric'],
    label: '指标口径', headline: '103 家企业主档',
    detail: '在同一发布快照中按企业主键计数，保留参与计算的企业 ID。',
  },
  {
    id: 'developer', name: '开发工程师', icon: IconCode, active: ['product', 'company', 'metric'],
    label: '应用交付', headline: '把关系与明细交给用户',
    detail: '复用上游对象与指标工件，为应用实现产品筛选、企业明细和证据下钻。',
  },
] as const

const nodes = [
  {
    id: 'material', name: '顺丁橡胶', type: '原材料', icon: IconStorage, x: 17, y: 38,
    detail: '价格变动的起点，在同一场景快照中通过本体关系查询一跳下游产品。',
  },
  {
    id: 'product', name: '下游产品', type: '产品', icon: IconApps, x: 50, y: 28,
    detail: '连接原料与经营企业。开发工程师可以沿用这段关系做产品筛选。',
  },
  {
    id: 'company', name: '经营企业', type: '企业', icon: IconStorage, x: 83, y: 38,
    detail: '企业主档使用唯一编码，沿多条影响路径找到同一企业时可以按编码去重。',
  },
  {
    id: 'metric', name: '企业数量', type: '指标', icon: IconDashboard, x: 66, y: 74,
    detail: '固定快照包含 103 家企业主档，按主键计数后可以核对参与计算的企业明细。',
  },
] as const

const edges = [
  { start:nodes[0], end:nodes[1] },
  { start:nodes[1], end:nodes[2] },
  { start:nodes[2], end:nodes[3] },
]

const cases = [
  {
    id:'river-relief', name:'澜江洪灾跨区转移', domain:'沿江应急转移', icon:IconSafe,
    detail:'按家庭整户与无障碍条件生成转移去向，模拟关闭接收点与道路后复核新旧方案差异。',
  },
  {
    id:'bay-coldchain', name:'海湾港冷链多仓联调', domain:'港区温控物流', icon:IconStorage,
    detail:'按温控、封闭月台与预算约束生成分仓计划，中断线路后实时对照库位与费用变化。',
  },
  {
    id:'supply-rubber', name:'顺丁橡胶涨价影响分析', domain:'产业与供应链', icon:IconShareAlt,
    detail:'沿原料、下游产品与经营企业的关系追踪影响，去重核对候选企业与证据链。',
  },
] as const

type OntologyNode = typeof nodes[number]

function OntologyEdges({ active, selected }: { active: readonly OntologyNode['id'][]; selected?: OntologyNode }) {
  const ref = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = ref.current
    const context = canvas?.getContext('2d')
    if (!canvas || !context) return

    const preference = window.matchMedia('(prefers-reduced-motion: reduce)')
    const started = performance.now()
    const duration = 2400
    const radius = 4
    let frame = 0
    let width = 0
    let height = 0

    const draw = (now: number) => {
      if (!width || !height) return
      context.clearRect(0, 0, width, height)
      const elapsed = now - started
      const showParticles = !preference.matches && elapsed < duration

      edges.forEach(({ start, end }, index) => {
        const x = (start.x * width) / 100
        const y = (start.y * height) / 100
        const nextX = (end.x * width) / 100
        const nextY = (end.y * height) / 100
        const midpoint = (x + nextX) / 2
        const isActive = active.includes(start.id) && active.includes(end.id)
        const isSelected = selected && (selected.id === start.id || selected.id === end.id)
        const color = isSelected ? '#cde8ff' : '#c0acf7'
        context.beginPath()
        context.moveTo(x, y)
        context.bezierCurveTo(midpoint, y, midpoint, nextY, nextX, nextY)
        context.strokeStyle = isActive || isSelected ? color : 'rgba(192,172,247,.38)'
        context.lineWidth = isSelected ? 2 : isActive ? 1.6 : 1
        context.setLineDash(isActive || isSelected ? [] : [4, 5])
        context.stroke()

        if (!showParticles || (!isActive && !isSelected)) return
        const phase = elapsed / 1030 - index * .19
        const t = phase - Math.floor(phase)
        const inverse = 1 - t
        const particleX = inverse ** 3 * x + 3 * inverse * t * midpoint + t ** 3 * nextX
        const particleY = (inverse ** 3 + 3 * inverse ** 2 * t) * y + (3 * inverse * t ** 2 + t ** 3) * nextY
        context.save()
        context.globalAlpha = Math.min(1, (duration - elapsed) / 590)
        context.shadowColor = '#c0acf7'
        context.shadowBlur = 13
        context.fillStyle = '#f2e6ff'
        context.beginPath()
        context.arc(particleX, particleY, radius, 0, Math.PI * 2)
        context.fill()
        context.restore()
      })

      if (showParticles) frame = requestAnimationFrame(draw)
    }

    const resize = () => {
      cancelAnimationFrame(frame)
      const bounds = canvas.getBoundingClientRect()
      width = bounds.width
      height = bounds.height
      const scale = Math.min(window.devicePixelRatio || 1, 2)
      canvas.width = width * scale
      canvas.height = height * scale
      context.setTransform(scale, 0, 0, scale, 0, 0)
      draw(performance.now())
    }

    const observer = new ResizeObserver(resize)
    observer.observe(canvas)
    preference.addEventListener('change', resize)
    resize()
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
      preference.removeEventListener('change', resize)
    }
  }, [active, selected])

  return <canvas ref={ref} className="portal-ontology-edges" aria-hidden="true"/>
}

function OntologyPreview() {
  const {t} = useLanguage()
  const [selectedRole, setSelectedRole] = useState(0)
  const [selectedNode, setSelectedNode] = useState<OntologyNode>()
  const role = roles[selectedRole]
  const active: readonly OntologyNode['id'][] = role.active

  return <figure className="portal-ontology" id="portal-semantics" aria-labelledby="portal-ontology-title">
    <header className="portal-ontology-header">
      <div className="portal-ontology-title">
        <span className="portal-ontology-glyph"><IconShareAlt aria-hidden="true"/></span>
        <div><strong id="portal-ontology-title">{t('语义对齐演示')}</strong><span>{t('顺丁橡胶涨价影响分析')}</span></div>
      </div>
      <span className="portal-snapshot"><IconCheck aria-hidden="true"/> {t('同一发布快照')}</span>
    </header>
    <div className="portal-roles" role="group" aria-label={t('切换协作角色')}>
      {roles.map(({ icon: Icon, id, name }, index) => <button type="button" key={id}
        onClick={() => { setSelectedRole(index); setSelectedNode(undefined) }} aria-pressed={selectedRole === index}>
        <Icon aria-hidden="true"/> <span>{t(name)}</span>
      </button>)}
    </div>
    <div className="portal-ontology-map" role="group" aria-label={t('本体对象与指标，选择节点查看说明')}>
      <OntologyEdges active={active} selected={selectedNode}/>
      {nodes.map(node => <button type="button" key={node.id}
        aria-pressed={selectedNode?.id === node.id}
        onClick={() => setSelectedNode(current => current?.id === node.id ? undefined : node)}
        className={'portal-graph-node' + (active.includes(node.id) ? ' is-active' : '')}
        style={{ left: `${node.x}%`, top: `${node.y}%` }}>
        <span><node.icon aria-hidden="true"/> {t(node.type)}</span><strong>{t(node.name)}</strong>
      </button>)}
      <span className="portal-map-edge-label portal-map-edge-first">{t('下游')}</span>
      <span className="portal-map-edge-label portal-map-edge-second">{t('经营')}</span>
      <span className="portal-map-edge-label portal-map-edge-third">{t('主键去重')}</span>
      <span className="portal-map-hint"><IconThunderbolt aria-hidden="true"/> {t('点击节点查看说明')}</span>
    </div>
    <figcaption className="portal-ontology-caption" aria-live="polite">
      <span>{t(selectedNode?.type ?? role.label)}</span>
      <div key={selectedNode?.id ?? role.id}>
        <strong>{t(selectedNode?.name ?? role.headline)}</strong><p>{t(selectedNode?.detail ?? role.detail)}</p>
      </div>
    </figcaption>
  </figure>
}

export function Portal() {
  const {t, en} = useLanguage()
  const [menuOpen, setMenuOpen] = useState(false)
  return <div className="portal" id="portal">
    <header className="portal-header">
      <div className="portal-wrap portal-header-inner">
        <a className="portal-brand" href="#portal" aria-label={t('OpenOntologyAgent 首页')}>
          <span className="portal-brand-glyph" aria-hidden="true"><IconShareAlt/></span>
          <span>OpenOntologyAgent</span>
        </a>
        <button className="portal-menu" type="button" aria-label={menuOpen ? t('收起导航') : t('展开导航')}
          aria-expanded={menuOpen} aria-controls="portal-navigation" onClick={() => setMenuOpen(value => !value)}>
          {menuOpen ? <IconClose aria-hidden="true"/> : <IconMenuFold aria-hidden="true"/>}
        </button>
        <nav className={menuOpen ? 'portal-navigation is-open' : 'portal-navigation'} id="portal-navigation" aria-label={t('门户导航')}>
          <a href="#portal-semantics" onClick={() => setMenuOpen(false)}>{t('语义对齐')}</a>
          <a href="#portal-workflow" onClick={() => setMenuOpen(false)}>{t('协作流程')}</a>
          <a href="#portal-cases" onClick={() => setMenuOpen(false)}>{t('应用场景')}</a>
        </nav>
        <div className="portal-actions"><LanguageSwitch/>
          <a className="portal-button portal-button-nav" href="#login">{t('进入工作台')} <IconRight aria-hidden="true"/></a>
        </div>
      </div>
    </header>

    <main>
      <section className="portal-hero">
        <div className="portal-wrap portal-hero-inner">
          <div className="portal-hero-copy">
            <span className="portal-kicker"><span/> {t('本体驱动的多 Agent 研发平台')}</span>
            <h1>{en ? <>One ontology<br/>for all <span className="portal-display-latin">agents</span></> : <>同一套业务语义<br/>贯穿 <span className="portal-display-latin">Agent</span> 协作</>}</h1>
            <p>{t('把业务对象、关系、指标和规则发布为一份本体快照。各角色据此拆解需求、核验证据并交付可运行的应用。')}</p>
            <div className="portal-hero-actions">
              <a className="portal-button portal-button-primary" href="#login">{t('开始协作')} <IconRight aria-hidden="true"/></a>
              <a className="portal-button portal-button-quiet" href="#portal-workflow">{t('浏览协作演示')} <IconDown aria-hidden="true"/></a>
            </div>
            <ul className="portal-protocols" aria-label={t('平台能力')}>
              <li><IconShareAlt aria-hidden="true"/> {t('A2A 任务交接')}</li>
              <li><IconApps aria-hidden="true"/> {t('MCP 工具接入')}</li>
              <li><IconHistory aria-hidden="true"/> {t('全链路回放')}</li>
            </ul>
          </div>
          <OntologyPreview/>
        </div>
      </section>

      <PortalStory/>

      <section className="portal-cases" id="portal-cases">
        <div className="portal-wrap">
          <div className="portal-section-heading portal-cases-heading">
            <div><h2>{t('用真实的业务关系检验协作')}</h2><p>{t('选择一个场景，带着已有的本体数据和团队进入工作台。')}</p></div>
            <a className="portal-case-directory" href={'#login?next=' + encodeURIComponent('ontology/scenes')}>{t('查看全部业务场景')} <IconRight aria-hidden="true"/></a>
          </div>
          <div className="portal-case-grid">
            {cases.map(({ id, name, domain, icon:Icon, detail }) => <a key={id}
              href={'#login?next=' + encodeURIComponent(`workspace?scene=${id}`)} className="portal-case">
              <div className="portal-case-meta"><Icon aria-hidden="true"/><span>{t(domain)}</span></div>
              <h3>{t(name)}</h3>
              <p>{t(detail)}</p>
              <span className="portal-case-action">{t('使用此场景')} <IconRight aria-hidden="true"/></span>
            </a>)}
          </div>
        </div>
      </section>
    </main>

    <footer className="portal-footer">
      <div className="portal-wrap portal-footer-inner">
        <a className="portal-brand" href="#portal"><span className="portal-brand-glyph" aria-hidden="true"><IconShareAlt/></span><span>OpenOntologyAgent</span></a>
        <a href="#login">{t('进入工作台')} <IconRight aria-hidden="true"/></a>
      </div>
    </footer>
  </div>
}
