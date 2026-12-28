import { useState } from 'react'
import { Button, Select, Tabs } from '@arco-design/web-react'
import { IconArrowRight, IconFullscreen, IconPlus } from '@arco-design/web-react/icon'
import { ruleSource } from './configuration'
import type { Scene, DomainTemplate, OntologyLinkType, OntologyObjectType } from './api'
import { DependencyGraph, Empty, Fields } from './components'
import { OntologyDag } from './OntologyDag'
import './domainTemplateDetail.css'

export type TemplateSection = 'graph' | 'metrics' | 'rules'

export function templateHref(id: string, section: TemplateSection = 'graph') {
  return '#ontology/models/' + encodeURIComponent(id) + (section === 'graph' ? '' : '/' + section)
}

const aggregationNames: Record<string, string> = { count: '计数', sum: '求和', avg: '平均值' }
const cardinalities: Record<string, string> = { '1:1': '一对一', '1:N': '一对多', 'N:1': '多对一', 'N:N': '多对多' }

export function DomainTemplateDetail({ template, section, onDerive, scenes, onConfigure }: {
  scenes:Scene[]; onConfigure:(id:string)=>void
  template: DomainTemplate; section: TemplateSection; onDerive: () => void
}) {
  const types = new Map(template.models.flatMap(model => (model.objects ?? []).map(type => [type.id, type] as const)))
  const links = new Map(template.models.flatMap(model => (model.links ?? []).map(link => [link.id, link] as const)))
  const typeName = (id: string) => types.get(id)?.name ?? id

  return <section id="model-details" className="panel domain-template-detail" aria-labelledby="model-details-title">
    <header className="scene-detail-heading">
      <div className="model-detail-title">
        <h3 id="model-details-title">{template.name}</h3>
        <small title={template.revision}>模板版本 <code>{template.revision.slice(0, 12)}</code></small>
      </div>
      <Button size="small" type="primary" icon={<IconPlus/>} onClick={onDerive}>基于模型新建场景</Button>
    </header>
    <Tabs activeTab={section} onChange={key => { window.location.hash = templateHref(template.id, key as TemplateSection) }} destroyOnHide>
      <Tabs.TabPane key="graph" title="模型图谱">
        <TemplateGraph template={template} types={types} links={links} />
      </Tabs.TabPane>
      <Tabs.TabPane key="metrics" title={'预置指标（' + template.metrics.length + '）'}>
        <div className="domain-reference">
          <ul className="domain-detail-list domain-measures">{template.metrics.map(metric => {
            const type = types.get(metric.object_type)
            const fieldName = (key: string) => type?.fields?.find(field => field.name === key)?.label || key
            const filters = Object.entries(metric.filters ?? {}).map(([key, value]) => fieldName(key) + ' = ' + String(value))
            return <li key={metric.id}>
              <strong>{metric.name}</strong>
              <Fields values={{
                统计对象: typeName(metric.object_type), 聚合方式: aggregationNames[metric.kind] ?? metric.kind,
                计量字段: metric.field ? fieldName(metric.field) : undefined,
                单位: metric.unit || undefined,
                分组关系: metric.group_link_type ? links.get(metric.group_link_type)?.name ?? metric.group_link_type : undefined,
                筛选条件: filters.length ? filters : undefined,
              }}/>
            </li>
          })}</ul>
          {!template.metrics.length && <Empty>暂无指标</Empty>}
        </div>
      </Tabs.TabPane>
      <Tabs.TabPane key="rules" title="默认业务规则">
        <div className="domain-reference">
          <p>新建场景时可沿用这段说明。场景或数据快照有自己的规则时，优先使用对应配置。任务读取场景发布时保存的规则。</p>
          {template.business_rules ? <p className="domain-rule-text">{template.business_rules}</p> : <Empty>暂无默认业务规则</Empty>}
          <h4>引用此模型的场景</h4>
          {scenes.filter(s => s.template_id === template.id).map(s => <div key={s.id} className="rule-usage">
            <Button type="text" onClick={() => onConfigure(s.id)}>{s.name}</Button>
            <span>{ruleSource(s)}{s.template_revision !== template.revision && ' · 其他模型版本'}{s.has_changes && ' · 当前草稿'}</span>
          </div>)}
          {!scenes.some(s => s.template_id === template.id) && <Empty>尚无引用场景</Empty>}
        </div>
      </Tabs.TabPane>
    </Tabs>
  </section>
}

function TemplateGraph({ template, types, links }: {
  template: DomainTemplate; types: Map<string, OntologyObjectType>; links: Map<string, OntologyLinkType>
}) {
  const [typeId, setTypeId] = useState('')
  const [linkId, setLinkId] = useState('')
  const [showAll, setShowAll] = useState(true)
  const activeType = types.get(typeId) ?? types.get(template.metrics[0]?.object_type) ?? types.values().next().value
  const activeLink = links.get(linkId)
  const nearby = Array.from(links.values()).filter(link => link.source === activeType?.id || link.target === activeType?.id)
  const graphLinks = showAll ? Array.from(links.values()) : nearby
  const graphTypeIds = new Set([activeType?.id, ...graphLinks.flatMap(link => [link.source, link.target])])
  const graphTypes = Array.from(types.values()).filter(type => showAll || graphTypeIds.has(type.id))
  const typeName = (id: string) => types.get(id)?.name ?? id
  const selectType = (id: string) => {
    setTypeId(id)
    setLinkId('')
  }

  return <section className="domain-graph-panel" aria-label="领域模型图谱">
    <div className="domain-graph-toolbar">
      <Select aria-label="定位对象类型" showSearch value={activeType?.id} onChange={selectType}
        options={Array.from(types.values()).map(type => ({ value: type.id, label: type.name }))}/>
      <div className="domain-graph-actions">
        <div className="graph-scope" role="group" aria-label="关系图范围">
          <button type="button" aria-pressed={showAll} onClick={() => { setShowAll(true); setLinkId('') }}>完整模型</button>
          <button type="button" aria-pressed={!showAll} onClick={() => { setShowAll(false); setLinkId('') }}>直接关系</button>
        </div>
      </div>
    </div>
    <div className="domain-graph-layout">
      <div className="domain-canvas">
        <OntologyDag label="领域模型对象与关系 DAG" selected={activeLink ? undefined : activeType?.id} selectedEdge={linkId}
          onNode={selectType} onEdge={setLinkId}
          nodes={graphTypes.map(type => ({ id: type.id, title: type.name, subtitle: `${type.fields?.length ?? 0} 个字段 · ${type.id}` }))}
          edges={graphLinks.map(link => ({ ...link, label: link.name }))}/>
      </div>
      <aside className="domain-selection" aria-label="图谱选中项详情">
        {activeLink ? <>
          <p className="domain-selection-type">关系类型</p><h3>{activeLink.name}</h3>
          <Fields values={{ 关系编码: activeLink.id, 关联起点: typeName(activeLink.source),
            关联终点: typeName(activeLink.target),
            关系基数: cardinalities[activeLink.cardinality ?? ''] ?? activeLink.cardinality }}/>
          <div className="domain-selection-links">
            {[...new Set([activeLink.source, activeLink.target])].map(id =>
              <button type="button" className="text-button" key={id} onClick={() => selectType(id)}>{typeName(id)} <IconArrowRight/></button>)}
          </div>
        </> : activeType && <>
          <p className="domain-selection-type">对象类型</p><h3>{activeType.name}</h3>
          <code>{activeType.id}</code>
          <TypeProperties type={activeType}/>
          {nearby.length > 0 && <>
            <h4>直接关系</h4>
            <ul className="domain-nearby">{nearby.map(link => <li key={link.id}>
              <button type="button" className="text-button" onClick={() => setLinkId(link.id)}>
                {link.name} <small>{link.source === activeType.id ? typeName(link.target) : typeName(link.source)}</small>
              </button>
            </li>)}</ul>
          </>}
        </>}
      </aside>
    </div>
  </section>
}

function TypeProperties({ type }: { type: OntologyObjectType }) {
  return <>
    {type.description && <p className="domain-type-description">{type.description}</p>}
    {!!type.fields?.length && <ul className="domain-fields">{type.fields.map(field => <li key={field.name}>
      <span title={field.name}>{field.label || field.name}</span>
      <code>{[field.type, field.unit, field.required ? '必填' : ''].filter(Boolean).join(' · ')}</code>
    </li>)}</ul>}
  </>
}
