import { IconApps, IconBranch, IconCode, IconFile, IconHistory, IconShareAlt, IconUser, IconUserGroup } from '@arco-design/web-react/icon'
import type { ArchitectureEvidence } from './architectureEvidence'
import { useLanguage } from './Language'
import './flowDiagram.css'

type Step = 0 | 1 | 2 | 3 | 4

function Wire({ protocol, forward, backward }: { protocol: 'A2A' | 'MCP'; forward: boolean; backward: boolean }) {
  const {t} = useLanguage()
  const label = protocol === 'A2A'
    ? (backward ? t('交回结果') : t('任务分派'))
    : (backward ? t('返回明细') : t('本体查询'))
  return <div className="flow-wire" data-direction={forward ? 'forward' : backward ? 'backward' : 'idle'}>
    <span>{protocol}</span>
    <svg viewBox="0 0 100 22" preserveAspectRatio="none" aria-hidden="true">
      <path className="flow-wire-out" d="M0 6 H100" pathLength="100"/>
      <path className="flow-wire-back" d="M100 16 H0" pathLength="100"/>
      <path className="flow-wire-arrow" d="M86 3 L90 6 L86 9 M14 13 L10 16 L14 19"/>
      <path className="flow-wire-pulse flow-wire-plus" d="M0 6 H100" pathLength="100"/>
      <path className="flow-wire-pulse flow-wire-minus" d="M100 16 H0" pathLength="100"/>
    </svg>
    <small>{label}</small>
  </div>
}

function ObjectTree({ evidence, active }: { evidence?: ArchitectureEvidence; active: boolean }) {
  const {t, en} = useLanguage()
  const anchor = evidence?.anchor
  const rows = evidence?.related.slice(0, 2)
  return <div className="flow-tree" data-active={active}>
    <div className="flow-object" title={anchor?.name}>
      <IconFile aria-hidden="true"/><strong>{anchor?.name || t('业务对象')}</strong>
    </div>
    {rows ? <ul className="flow-relations">
      {rows.map(row => <li key={row.relation + row.id} title={row.name}>
        <span>{row.phase && <b className="flow-phase">{row.phase}</b>}{row.name}</span>
        {row.date && <time dateTime={row.date}>{row.date}</time>}
      </li>)}
      {evidence && evidence.related.length > rows.length && <li className="flow-more">{en ? '+' : '另有 '}{evidence.related.length - rows.length}{en ? ' linked records' : ' 条关联'}</li>}
    </ul> : <div className="flow-relations-placeholder">{t('关联对象与来源')}</div>}
  </div>
}

export function FlowDiagram({ evidence, expertName, step, playing = false }: {
  evidence?: ArchitectureEvidence; expertName: string; step: Step; playing?: boolean
}) {
  const {t} = useLanguage()
  return <figure className="flow-diagram" data-step={step} data-paused={!playing} aria-label={t('研发协作架构')}>
    <div className="flow-plot">
      <section className="flow-node flow-orchestrator" data-active={step === 1 || step === 4}>
        <div className="flow-icon flow-orchestrator-icon"><IconBranch aria-hidden="true"/></div>
        <h3>{t('研发编排器')}</h3><p>{t('拆解需求，安排任务依赖')}</p>
      </section>
      <Wire protocol="A2A" forward={step === 1} backward={step === 4}/>
      <section className="flow-node flow-team" data-active={step === 1 || step === 2 || step === 4}>
        <h3><IconUserGroup aria-hidden="true"/>{t('Agent 团队')}</h3>
        <div className="flow-members">
          <div className="flow-role-group"><small>{t('研发角色')}</small><p>{t('产品')}<span>·</span>{t('架构')}<span>·</span>{t('开发')}<span>·</span>{t('测试')}</p></div>
          <div className="flow-expert"><IconUser aria-hidden="true"/><strong>{expertName}</strong></div>
        </div>
      </section>
      <Wire protocol="MCP" forward={step === 2} backward={step === 3}/>
      <section className="flow-node flow-ontology" data-active={step === 2 || step === 3}>
        <h3><IconShareAlt aria-hidden="true"/>{t('业务本体')}</h3>
        <ObjectTree evidence={evidence} active={step >= 3}/>
      </section>
    </div>
    <figcaption className="flow-delivery">
      <b>{t('研发交付')}</b><ul><li><IconApps aria-hidden="true"/>{t('业务应用')}</li><li><IconCode aria-hidden="true"/>{t('应用源码')}</li><li><IconHistory aria-hidden="true"/>{t('运行回放')}</li></ul>
    </figcaption>
  </figure>
}
