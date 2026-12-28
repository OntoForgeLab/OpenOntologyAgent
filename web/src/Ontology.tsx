import { useEffect, useMemo, useRef, useState } from 'react'
import { applicationLink } from './applicationBridge'
import {
  Button, Checkbox, Descriptions, Drawer, Form, Input, Message, Select, Spin, Table, Tabs, Tag,
} from '@arco-design/web-react'
import { IconPlus, IconSearch } from '@arco-design/web-react/icon'
import {
  api, errorText, type Agent, type Dataset, type DomainTemplate, type EvidenceReview, type MetricResult, type OntologyLink, type OntologyLinkType,
  type Discussion, type FunctionRef, type OntologyFunction, type OntologyMetric, type OntologyModel, type OntologyObject, type OntologyObjectType, type Run, type Scene, type SceneSnapshot, type Team,
} from './api'
import { DependencyGraph, Empty, ErrorBanner, Fields, Panel, publicUrl, Raw, StatusTag, Value } from './components'
import { TeamRoster } from './teamConfig'
import { latestSceneApplication } from './sceneApplications'
import { DomainTemplateDetail, templateHref, type TemplateSection } from './DomainTemplateDetail'
import { DomainModelImport, ScenePackageImport } from './ScenePackageImport'
import './sceneCatalog.css'
import { WorkspaceEditor } from './WorkspaceEditor'
import { DispatchEditor, ExperienceEditor } from './DispatchEditor'
import { checkRef, ruleSource, withValidation } from './configuration'
import { functionHref, functionKey, publishedForScene } from './functionDraft'
import { SceneExecution, FunctionSource } from './SceneExecution'

interface Catalog {
  models: OntologyModel[]
  datasets: Dataset[]
  metrics: OntologyMetric[]
  templates: DomainTemplate[]
}

const emptyScene = (): Scene => ({ id: '', kind: '', name: '', summary: '', model_ids: [], data_snapshot: '', metric_ids: [] })

function fromTemplate(template: DomainTemplate): Scene {
  return {
    ...emptyScene(), template_id: template.id, template_revision: template.revision,
    model_ids: template.models.map(model => model.id), metric_ids: template.metrics.map(metric => metric.id),
  }
}

export function Ontology({
  view, scenes, teams, agents, runs, selectedId, available, onSelect, onSave, onConfigure, templateId, templateSection, bind, finishBinding,
}: {
  view: 'models' | 'scenes' | 'data';
  scenes: Scene[]; teams: Team[]; agents: Agent[]; runs: Run[]; selectedId: string; available: boolean;
  onSelect: (id: string) => void; onSave: () => Promise<void>; onConfigure: (id: string) => void
  templateId?: string; templateSection?: TemplateSection; bind?:FunctionRef; finishBinding:()=>void
}) {
  const [catalog, setCatalog] = useState<Catalog>()
  const [catalogVersion, setCatalogVersion] = useState(0)
  const [catalogError, setCatalogError] = useState('')
  const [draft, setDraft] = useState<Scene>()
  const [bindError, setBindError] = useState('')
  const [datasetFailure,setDatasetFailure] = useState('')
  const [saveError,setSaveError] = useState('')
  const [workspaceText, setWorkspaceText] = useState<string>()
  const [existing, setExisting] = useState(false)
  const [saving, setSaving] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const scene = scenes.find(item => item.id === selectedId) ?? scenes[0]
  const validator = checkRef(scene)
  const configuredTeam = scene?.delivery?.team?.id === scene?.team_id && scene?.delivery?.team || teams.find(team => team.id === scene?.team_id)
  const teamName = (id?: string, item = scene) => (id && item?.delivery?.team?.id === id ? item.delivery.team.name : teams.find(team => team.id === id)?.name) ?? (id || '运行时选用')
  const modelNames = (ids: string[]) => ids.map(id => catalog?.models.find(model => model.id === id)?.name ?? id).join('、')
  const templates = catalog?.templates ?? []
  const selectedTemplate = templateId ? templates.find(item => item.id === templateId) : templates[0]

  useEffect(() => {
    let current = true
    if (view === 'data') return
    setCatalogError('')
    Promise.all([api.models(), api.datasets(), api.metrics(), api.domainTemplates()]).then(([models, datasets, metrics, templates]) => {
      if (current) setCatalog({ models, datasets, metrics, templates })
    }).catch(error => { if (current) setCatalogError(errorText(error)) })
    return () => { current = false }
  }, [view, catalogVersion])

  useEffect(() => { setDraft(undefined) }, [view, templateId])

  const edit = (item?: Scene) => {
    setSaveError('')
    setExisting(Boolean(item))
    setWorkspaceText(item?.delivery?.workspace ? JSON.stringify(item.delivery.workspace, null, 2) : undefined)
    setDraft(item ? { ...item } : emptyScene())
  }

  useEffect(() => {
    setBindError('')
    if (!bind) return
    const target = scenes.find(item => item.id === selectedId)
    if (!target?.delivery) {
      setBindError('未找到要绑定的业务场景。请检查场景和已发布版本。')
      return
    }
    const controller = new AbortController()
    api.functions(controller.signal).then(items => {
      if (controller.signal.aborted) return
      const match = publishedForScene(items,target).find(fn => functionKey(fn) === functionKey(bind))
      if (!match) return setBindError('此版本不可用或与所选场景不兼容。')
      edit(withValidation(target,match,!!target.delivery?.discussion))
    }).catch(err => { if (!controller.signal.aborted) setBindError(errorText(err)) })
    return () => controller.abort()
  }, [bind, selectedId])

  const closeDraft = () => {
    setDraft(undefined)
    finishBinding()
  }

  const derive = (template: DomainTemplate) => {
    setSaveError('')
    setWorkspaceText(undefined)
    setExisting(false)
    setDraft(fromTemplate(template))
  }

  // Deriving from a dataset also makes its delivery settings editable before first publication.
  const datasetToLoad = draft && !draft.delivery ? draft.data_snapshot : ''
  useEffect(() => {
    setDatasetFailure('')
    if (!datasetToLoad) return
    const controller = new AbortController()
    api.dataset(datasetToLoad,controller.signal).then(({scene}) => {
      if (controller.signal.aborted || !scene.delivery) return
      setDraft(previous => previous?.data_snapshot === datasetToLoad && !previous.delivery
        ? {...previous,delivery:scene.delivery,team_id:previous.team_id ?? scene.team_id ?? scene.delivery?.team?.id} : previous)
    }).catch(err => {if (!controller.signal.aborted) setDatasetFailure(errorText(err))})
    return () => controller.abort()
  }, [datasetToLoad])

  const save = async (publish: boolean) => {
    if (!draft) return
    if (!/^[a-zA-Z0-9_-]+$/.test(draft.id) || !draft.name.trim() || !draft.data_snapshot || !draft.model_ids.length) {
      Message.error('填写场景编码、名称，并选择数据和领域模型。')
      return
    }
    setSaveError('')
    setSaving(true)
    try {
      const { revision, published_team_id, has_changes, ...definition } = draft
      if (definition.business_rules_source === 'scene' && !definition.business_rules?.trim()) {
        throw new Error('请填写场景规则，或选择「明确停用」。')
      }
      if (definition.business_rules_source === 'inherit' || definition.business_rules_source === 'template') {
        definition.business_rules = undefined
      }
      if (workspaceText !== undefined && definition.delivery?.workspace) {
        let workspace
        try { workspace = JSON.parse(workspaceText) }
        catch { throw new Error('应用交互与验收配置的 JSON 格式有误，请检查括号和逗号。') }
        if (!workspace || typeof workspace !== 'object' || Array.isArray(workspace)) throw new Error('请填写应用交互与验收配置对象。')
        definition.delivery = {...definition.delivery, workspace}
      }
      if (definition.team_id && definition.team_id !== definition.delivery?.team?.id) {
        const team = teams.find(item => item.id === definition.team_id)
        const delivery = definition.delivery ?? (await api.dataset(draft.data_snapshot)).scene.delivery
        if (!team || !delivery) throw new Error('请选用可读取的团队与场景数据')
        const members = team.agent_ids.map(id => {
          const agent = agents.find(item => item.id === id)
          if (!agent) throw new Error('团队角色不存在：' + id)
          const { id: roleId, name, instructions, tools, outputs, specialties, version, prompt_templates } = agent
          return { id: roleId, name, instructions, tools, outputs, specialties, version, prompt_templates }
        })
        definition.delivery = { ...delivery, team, agents: members }
      }
      const saved = await api.saveScene({ ...definition, name: draft.name.trim() }, existing)
      // Keep a saved draft editable even if publication validation fails.
      setExisting(true)
      setDraft(saved)
      onSelect(saved.id)
      if (publish) await api.publishScene(saved.id)
      closeDraft()
      if (view === 'models') onConfigure(saved.id)
      Message.success(publish ? '场景已保存并发布' : '场景配置已保存')
    } catch (error) {
      setSaveError(errorText(error))
      Message.error(errorText(error))
    } finally {
      await onSave()
      setSaving(false)
    }
  }

  const publish = async () => {
    if (!scene) return
    setPublishing(true)
    try {
      const result = await api.publishScene(scene.id)
      await onSave()
      Message.success(`已发布 ${result.revision}`)
    } catch (error) {
      Message.error(errorText(error))
    } finally {
      setPublishing(false)
    }
  }

  const publishedData = scene?.revision
    ? <PublishedSceneData key={scene.id + '@' + scene.revision} sceneId={scene.id} revision={scene.revision} runs={runs} draft={scene} inline={view === 'scenes'}/>
    : scene && <Panel><Empty>发布此场景后即可浏览对象实例和指标</Empty></Panel>

  const sceneEditor = <Drawer {...{ role: 'dialog', 'aria-modal': true, 'aria-label': '场景配置', tabIndex: -1 }} autoFocus focusLock
    title={existing ? '编辑场景配置' : '新建业务场景'} visible={Boolean(draft)}
    width={draft?.delivery?.experience ? "min(100vw, 752px)" : "min(100vw, 580px)"}
    onCancel={() => !saving && closeDraft()}
    footer={<div className="drawer-actions">
      <Button onClick={closeDraft} disabled={saving}>取消</Button>
      <Button onClick={() => void save(false)} disabled={saving || !catalog}>保存配置</Button>
      <Button type="primary" loading={saving} disabled={!catalog} onClick={() => void save(true)}>保存并发布</Button>
    </div>}>
    {bind && <div className="draft-note">已预选核验函数 <code>{bind.code} · {bind.revision.slice(0,12)}</code>。请核对场景配置，保存并发布后对新任务生效。{scene?.has_changes && '注意，场景草稿中还有其他修改。'}</div>}
    {datasetFailure && <ErrorBanner>无法预览快照的交付设置。{datasetFailure}</ErrorBanner>}
    {saveError && <ErrorBanner>{saveError}</ErrorBanner>}
    {draft && catalog && <SceneEditor draft={draft} existing={existing} catalog={catalog} teams={teams} agents={agents}
      onChange={next => { if (next.data_snapshot !== draft.data_snapshot) setWorkspaceText(undefined); setDraft(next) }}/> }
    {draft?.delivery?.workspace && <WorkspaceEditor dataset={draft.data_snapshot}
      text={workspaceText ?? JSON.stringify(draft.delivery.workspace,null,2)} onChange={setWorkspaceText}/>}
    {!catalog && (catalogError ? <ErrorBanner>{catalogError}</ErrorBanner> : <Spin/>)}
  </Drawer>

  if (view === 'data') return <div className="page">
    <div className="page-actions">
      <div><h2>场景数据</h2></div>
    </div>
    <Panel>
      {scene ? <div className="toolbar scene-toolbar">
        <Select aria-label="选择场景" value={scene.id} onChange={onSelect}
          options={scenes.map(item => ({ value: item.id, label: item.name }))}/>
        <StatusTag status={scene.revision ? 'published' : 'draft'}/>
        <Button onClick={() => onConfigure(scene.id)}>返回业务场景</Button>
      </div> : <Empty>{available ? '暂无可查看的场景' : '场景列表暂时无法加载'}</Empty>}
    </Panel>
    {publishedData}
  </div>

  if (view === 'models') return <div className="page scene-catalog">
    <div className="page-actions">
      <div><h2>领域模型</h2>{catalog && <span className="scene-count">{templates.length} 个</span>}</div>
      <DomainModelImport onImported={async () => { setCatalogVersion(version => version + 1) }}/>
    </div>
    {catalogError && <ErrorBanner>{catalogError}</ErrorBanner>}
    {templates.length ? <>
      <div className="scene-table-shell"><table className="scene-table model-table" aria-label="领域模型列表">
        <thead><tr>
          <th scope="col" className="model-cell-name">模型名称</th>
          <th scope="col" className="model-cell-version">版本</th>
          <th scope="col" className="model-cell-structure">模型结构</th>
        </tr></thead>
        <tbody>{templates.map(template => {
          const active = template.id === selectedTemplate?.id
          const href = templateHref(template.id)
          return <tr key={template.id} className={active ? 'is-current' : undefined} onClick={event => {
            if (!(event.target instanceof Element && event.target.closest('a'))) window.location.hash = href
          }}>
            <td className="model-cell-name">
              <a className="scene-choice model-choice" href={href} aria-current={active} aria-controls="model-details">{template.name}</a>
              {template.summary && <small className="scene-summary">{template.summary}</small>}
            </td>
            <td className="model-cell-version"><code>{[...new Set(template.models.map(model => model.revision))].join('、')}</code></td>
            <td className="model-cell-structure"><div className="model-structure">
              <span>{template.object_types} 种对象</span><span>{template.link_types} 种关系</span><span>{template.metrics.length} 项指标</span>
            </div></td>
          </tr>
        })}</tbody>
      </table></div>
      {selectedTemplate ? <DomainTemplateDetail key={selectedTemplate.id + '@' + selectedTemplate.revision}
        template={selectedTemplate} scenes={scenes} onConfigure={onConfigure} section={templateSection ?? 'graph'} onDerive={() => derive(selectedTemplate)}/>
        : <Panel><Empty>未找到指定的领域模型，请从列表选择。</Empty></Panel>}
    </> : catalog ? <Panel><Empty>暂无领域模型，可上传模型 JSON</Empty></Panel>
      : !catalogError && <div className="loading"><Spin/> 正在读取领域模型</div>}
    {sceneEditor}
  </div>

  return <div className="page scene-catalog">
    <div className="page-actions">
      <div><h2>业务场景</h2>{available && <span className="scene-count">{scenes.length} 个</span>}</div>
      <div className="toolbar">
        <ScenePackageImport onImported={async imported => {
          setCatalogVersion(version => version + 1)
          await onSave()
          onSelect(imported.id)
        }}/>
        <Button type="primary" icon={<IconPlus/>} onClick={() => edit()}>新建业务场景</Button>
      </div>
    </div>
    {catalogError && <ErrorBanner>{catalogError}</ErrorBanner>}
    {bindError && <ErrorBanner action={<Button onClick={finishBinding}>返回场景</Button>}>{bindError}</ErrorBanner>}
    {scene ? <>
      <div className="scene-table-shell"><table className="scene-table" aria-label="场景列表">
        <thead><tr>
          <th scope="col" className="scene-cell-name">场景名称</th><th scope="col" className="scene-cell-models">领域模型</th>
          <th scope="col" className="scene-cell-team">配置团队</th><th scope="col" className="scene-cell-status">发布状态</th>
        </tr></thead>
        <tbody>{scenes.map(item => <tr key={item.id} className={item.id === scene.id ? 'is-current' : undefined}
          onClick={() => onSelect(item.id)}>
          <td className="scene-cell-name">
            <button type="button" className="scene-choice" aria-pressed={item.id === scene.id} aria-controls="scene-details">{item.name}</button>
            {item.summary && <small className="scene-summary">{item.summary}</small>}
          </td>
          <td className="scene-cell-models">{modelNames(item.model_ids)}</td>
          <td className="scene-cell-team">{teamName(item.team_id, item)}</td>
          <td className="scene-cell-status">{item.has_changes ? <span>有未发布修改</span> : <StatusTag status={item.revision ? 'published' : 'draft'}/>}</td>
        </tr>)}</tbody>
      </table></div>
      <section id="scene-details" className="panel scene-detail" aria-labelledby="scene-detail-title">
        <header className="scene-detail-heading">
          <h3 id="scene-detail-title">{scene.name}</h3>
          <div className="toolbar">{scene.revision && <Button size="small" href={api.packageUrl(scene)} download>导出场景包</Button>}<Button size="small" onClick={() => edit(scene)}>编辑配置</Button>
            <Button size="small" loading={publishing} onClick={() => void publish()}>发布场景</Button></div>
        </header>
        <div className="scene-detail-body">
          <dl className="scene-facts">
            <div><dt>领域模型</dt><dd>{scene.template_id ? <>
              <a href={templateHref(scene.template_id)}>{catalog?.templates.find(item => item.id === scene.template_id)?.name ?? scene.template_id}</a>
              {' · '}<code title={scene.template_revision}>{scene.template_revision?.slice(0, 12)}</code>
            </> : modelNames(scene.model_ids)}</dd></div>
            <div><dt>数据快照</dt><dd><code>{scene.data_snapshot}</code></dd></div>
            <div><dt>{scene.has_changes ? '草稿函数' : '业务函数'}</dt>
              <dd>{validator ? <a href={functionHref(validator)}>{validator.code} · {validator.revision.slice(0,12)}</a> : '未绑定'}</dd>
            </div>
            <div><dt>业务规则</dt><dd>{ruleSource(scene)}</dd></div>
            <div><dt>方案协商</dt><dd>{scene.delivery?.discussion ? '按任务选择是否开启' : '未启用'}</dd></div>
            <div><dt>当前发布版</dt><dd>{scene.revision
              ? <code title={scene.revision}>{scene.revision.slice(0, 12)}</code> : '尚未发布'}</dd></div>
          </dl>
          <div className="scene-members">
            <h4>配置团队 · {teamName(scene.team_id)}</h4>
            {configuredTeam && <TeamRoster detailed ids={configuredTeam.agent_ids} agents={[...scene.delivery?.agents ?? [], ...agents]}/>}
            {scene.revision && scene.published_team_id !== scene.team_id && <small>已发布版团队 · {teamName(scene.published_team_id)}</small>}
          </div>
        </div>
      </section>
      {publishedData}
    </> : <Panel><Empty>{available ? '暂无场景，可新建场景并配置领域模型和数据。' : '场景列表暂时无法加载'}</Empty></Panel>}
    {sceneEditor}
  </div>
}

function SceneEditor({ draft, existing, catalog, teams, agents, onChange }: {
  draft: Scene; existing: boolean; catalog: Catalog; teams: Team[]; agents: Agent[]; onChange: (draft: Scene) => void
}) {
  const [archived, setArchived] = useState<DomainTemplate>()
  const [versionError, setVersionError] = useState('')
  const current = catalog.templates.find(item => item.id === draft.template_id && item.revision === draft.template_revision)
  const template = current ?? (archived?.id === draft.template_id && archived?.revision === draft.template_revision ? archived : undefined)
  useEffect(() => {
    setVersionError('')
    if (current || !draft.template_id || !draft.template_revision) return
    const controller = new AbortController()
    api.domainTemplate(draft.template_id, draft.template_revision, controller.signal).then(setArchived)
      .catch(error => { if (!controller.signal.aborted) setVersionError(errorText(error)) })
    return () => controller.abort()
  }, [current, draft.template_id, draft.template_revision])
  const dataset = catalog.datasets.find(item => item.id === draft.data_snapshot)
  const [archivedDataset, setArchivedDataset] = useState<SceneSnapshot>()
  const [datasetError, setDatasetError] = useState('')
  const needsArchive = Boolean(existing && !template?.data_snapshot && !dataset && draft.data_snapshot)
  useEffect(() => {
    setDatasetError('')
    if (!needsArchive) return
    const controller = new AbortController()
    api.dataset(draft.data_snapshot, controller.signal).then(setArchivedDataset)
      .catch(error => { if (!controller.signal.aborted) setDatasetError(errorText(error)) })
    return () => controller.abort()
  }, [needsArchive, draft.data_snapshot])
  const archive = needsArchive && draft.data_snapshot === archivedDataset?.scene.data_snapshot ? archivedDataset : undefined
  const delivery = draft.delivery
  const discussion = delivery?.discussion
  const setDiscussion = (value?: Discussion) => {
    if (delivery) onChange({...draft, delivery:{...delivery, discussion:value}})
  }
  const [functions, setFunctions] = useState<OntologyFunction[]>([])
  const [functionError, setFunctionError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    api.functions(controller.signal).then(items => {
      if (!controller.signal.aborted) setFunctions(items)
    }).catch(err => { if (!controller.signal.aborted) setFunctionError(errorText(err)) })
    return () => controller.abort()
  }, [])
  const choices = publishedForScene(functions,draft).sort((a,b)=>
    Number(a.origin==='archive') - Number(b.origin==='archive') || (b.version ?? 0) - (a.version ?? 0))
  const ref = checkRef(draft)
  const binding = choices.find(fn => fn.code === ref?.code && fn.revision === ref?.revision)
  const requiredFunction = choices.some(fn => fn.mandatory)
  const source = draft.business_rules_source ?? (draft.business_rules === '' ? 'disabled' : draft.business_rules ? 'scene' : 'inherit')
  const mode = ['dataset','none'].includes(source) ? 'inherit' : source === 'legacy' ? 'scene' : source
  const inherited = mode === 'template' ? template?.business_rules : dataset?.business_rules ?? archive?.scene.business_rules ?? template?.business_rules
  const models = template?.models ?? archive?.models ?? catalog.models
  const sceneTeams = delivery?.team ? [delivery.team, ...teams.filter(item => item.id !== delivery.team?.id)] : teams
  const team = sceneTeams.find(item => item.id === draft.team_id)
  const eligibleModels = models.filter(model => !dataset || dataset.model_ids.includes(model.id))
  const objects = new Set(models.filter(model => draft.model_ids.includes(model.id)).flatMap(model => model.objects.map(type => type.id)))
  const links = models.flatMap(model => model.links)
  const datasetMetrics = (archive?.metrics ?? catalog.metrics).filter(metric => {
    if (!draft.data_snapshot) return false
    if (dataset && !dataset.metric_ids.includes(metric.id)) return false
    if (!objects.has(metric.object_type)) return false
    const link = links.find(candidate => candidate.id === metric.group_link_type)
    return !metric.group_link_type || Boolean(link && objects.has(link.source) && objects.has(link.target))
  })
  const templateMetricIds = new Set(template?.metrics.map(metric => metric.id))
  const selectableMetrics = [...(template?.metrics ?? []),
    ...datasetMetrics.filter(metric => !templateMetricIds.has(metric.id))]
  const datasets = catalog.datasets.filter(item => {
    if (!item.id || !draft.template_id) return Boolean(item.id)
    if (!draft.model_ids.every(id => item.model_ids.includes(id))) return false
    if (!item.model_refs || !template) return true
    return template.models.every(model => item.model_refs?.some(ref => ref.id === model.id && ref.revision === model.revision))
  })
  const datasetOptions = [
    ...(needsArchive ? [{ value: draft.data_snapshot, label: '历史快照 · ' + draft.data_snapshot }] : []),
    ...datasets.map(item => {
      const revisions = [...new Set(item.model_refs?.map(ref => ref.revision))]
      return { value: item.id, label: [item.name, ...revisions].join(' · ') }
    }),
  ]
  const selectDataset = (id: string) => {
    const next = datasets.find(item => item.id === id)
    if (!next) return
    const base = next.kind === draft.kind && existing ? draft : {...draft, delivery:undefined, team_id:undefined}
    if (draft.template_id) {
      const metric_ids = draft.metric_ids?.filter(metricId => templateMetricIds.has(metricId) || next.metric_ids.includes(metricId))
      onChange({ ...base, data_snapshot: id, kind: next.kind, metric_ids })
    } else {
      onChange({ ...base, data_snapshot: id, kind: next.kind, model_ids: next.model_ids, metric_ids: next.metric_ids })
    }
  }
  return <Form layout="vertical">
    {existing && draft.template_id && <Form.Item label="来源模板">
      <strong>{template?.name ?? draft.template_id}</strong> · <code title={draft.template_revision}>{draft.template_revision?.slice(0, 12)}</code>
    </Form.Item>}
    {!existing && <Form.Item label="来源模板">
      <Select aria-label="来源模板" value={draft.template_id ?? ''} options={[
        { value: '', label: '独立配置' }, ...catalog.templates.map(item => ({ value: item.id, label: item.name })),
      ]} onChange={id => {
        const next = catalog.templates.find(item => item.id === id)
        onChange({ ...(next ? fromTemplate(next) : emptyScene()), id: draft.id, name: draft.name, summary: draft.summary })
      }}/>
    </Form.Item>}
    {versionError && <ErrorBanner>{versionError}</ErrorBanner>}
    {datasetError && <ErrorBanner>{datasetError}</ErrorBanner>}
    <Form.Item label="场景编码" required>
      <Input aria-label="场景编码" value={draft.id} disabled={existing} onChange={id => onChange({ ...draft, id })} placeholder="例如 public-evidence-review"/>
    </Form.Item>
    <Form.Item label="场景名称" required>
      <Input aria-label="场景名称" value={draft.name} onChange={name => onChange({ ...draft, name })}/>
    </Form.Item>
    <Form.Item label="场景说明">
      <Input.TextArea value={draft.summary} onChange={summary => onChange({ ...draft, summary })} autoSize={{ minRows: 2, maxRows: 4 }}/>
    </Form.Item>
    <Form.Item label="数据快照" required extra={draft.template_id && !template?.data_snapshot ? '只显示与模板模型兼容的数据快照。' : undefined}>
      {template?.data_snapshot ? <code>{draft.data_snapshot}</code> :
        <Select aria-label="数据快照" value={draft.data_snapshot || undefined} showSearch
          placeholder={datasetOptions.length ? '选择数据快照' : '暂无兼容的数据快照'}
          options={datasetOptions} onChange={selectDataset}/>}
    </Form.Item>
    <Form.Item label="业务规则来源" extra="参考说明提供给 Agent。强制校验由本体函数执行。">
      <Select aria-label="业务规则来源" value={mode} options={[
        {value:'inherit',label:'自动继承 · 优先使用数据快照，其次使用模型'},
        {value:'template',label:'沿用领域模型',disabled:!draft.template_id},
        {value:'scene',label:'场景自定义'}, {value:'disabled',label:'明确停用'},
      ]} onChange={choice => onChange({...draft, business_rules_source:choice,
        business_rules:choice === 'disabled' ? '' : choice === 'scene' ? draft.business_rules || inherited || '' : undefined})}/>
      {mode === 'scene' ? <Input.TextArea aria-label="业务规则" value={draft.business_rules ?? ''}
        onChange={business_rules => onChange({ ...draft, business_rules, business_rules_source:'scene' })}
        placeholder="填写场景统计口径与数据解读约定" autoSize={{ minRows: 4, maxRows: 12 }}/>
        : <p>{mode === 'disabled' ? '发布后不向模型传递场景说明。' : inherited ?? draft.business_rules ?? '暂无可继承的说明'}</p>}
    </Form.Item>
    {delivery?.dispatch && <Form.Item label="分配约束">
      <DispatchEditor policy={delivery.dispatch} models={models.filter(m=>draft.model_ids.includes(m.id))}
        onChange={dispatch=>onChange({...draft,delivery:{...delivery,dispatch}})}/>
    </Form.Item>}
    {delivery?.experience && <Form.Item label="交付应用">
      <ExperienceEditor value={delivery.experience} models={models.filter(m=>draft.model_ids.includes(m.id))}
        onChange={experience=>onChange({...draft,delivery:{...delivery,experience}})}/>
    </Form.Item>}
    {functionError && <ErrorBanner>{functionError}</ErrorBanner>}
    {delivery && (ref || !!choices.length) && <Form.Item label="本体核验函数" required={requiredFunction}
      extra={binding?.description || '正式任务使用此版本核验，关闭专家协商仍然执行。'}>
      <Select aria-label="本体核验函数" allowClear={!requiredFunction} value={functionKey(binding)}
        placeholder="选择兼容的已发布函数" disabled={!!functionError}
        options={choices.map(fn => ({value:functionKey(fn)!,label:fn.name+(fn.version ? ' · v'+fn.version : fn.origin==='archive' ? ' · 历史' : ' · 内置')+' · '+fn.revision.slice(0,12)}))}
        onChange={key => onChange(withValidation(draft,choices.find(fn => functionKey(fn) === key),!!discussion))}/>
      {binding && <><p><a href={functionHref(binding)} target="_blank" rel="noopener">查看业务函数与版本</a>{binding.base_function && ' · 同时执行内置核验'}</p><FunctionSource fn={binding}/></>}
      {ref && !binding && !!functions.length && <ErrorBanner>原函数 {ref.code} · {ref.revision.slice(0,12)} 不可用。请选择兼容版本。</ErrorBanner>}
    </Form.Item>}
    {delivery && <Form.Item label="方案协商" extra="专家按角色和本次需求自行确定目标。协商开关不改变本体核验。">
      <Checkbox checked={!!discussion} onChange={checked => onChange(withValidation(draft,ref,checked))}>允许独立提案和分歧判断</Checkbox>
    </Form.Item>}
    {discussion && <>
      {([['topic','补充议题'],['criteria','分歧判断标准']] as const).map(([field,label]) =>
        <Form.Item key={field} label={label}>
          <Input.TextArea aria-label={label} value={discussion[field] ?? ''} maxLength={1200} autoSize={{minRows:2,maxRows:6}}
            placeholder={field === 'topic' ? '留空使用任务需求' : '留空由架构师根据实际结果判断能否兼容'}
            onChange={value => setDiscussion({...discussion, [field]:value})}/>
        </Form.Item>)}
    </>}
    {delivery && <Form.Item label="验收说明" extra="每行一项，作为交付要求。可执行用例在下方独立配置。">
      <Input.TextArea aria-label="验收说明" value={delivery.acceptance?.join('\n') ?? ''} rows={3}
        onChange={text => onChange({...draft,delivery:{...delivery,acceptance:text.split('\n')}})}/>
    </Form.Item>}
    <Form.Item label="领域模型" required>
      {draft.template_id ? <div className="chip-row">{template ? template.models.map(model =>
        <Tag key={model.id}>{model.name} · {model.revision}</Tag>) : draft.model_ids.join('、')}</div> : <Select mode="multiple" value={draft.model_ids} placeholder="选择与快照匹配的模型"
        options={eligibleModels.map(model => ({ value: model.id, label: `${model.name} · ${model.revision}` }))}
        onChange={model_ids => onChange({ ...draft, model_ids, metric_ids: undefined })}/>}
    </Form.Item>
    <Form.Item label="预置指标" extra={draft.template_id ? '清空时启用模板预置指标。' : '不指定时启用与所选模型兼容的指标。'}>
      <Select aria-label="预置指标" mode="multiple" value={draft.metric_ids ?? (template?.metrics ?? datasetMetrics).map(metric => metric.id)}
        placeholder="选择与模型匹配的指标"
        disabled={Boolean(draft.template_id && !template)}
        options={selectableMetrics.map(metric => ({ value: metric.id, label: metric.unit ? `${metric.name}（${metric.unit}）` : metric.name }))}
        onChange={metric_ids => onChange({ ...draft, metric_ids })}/>
    </Form.Item>
    <Form.Item label="默认团队" extra="发布后，发起研发任务会自动选中该团队。">
      <Select aria-label="默认团队" value={draft.team_id || undefined} allowClear placeholder="运行时由系统推荐"
        options={sceneTeams.filter(item => !('kind' in item) || item.kind !== 'base').map(item =>
          ({ value:item.id, label:item.name + ' · ' + item.id + (item.version ? ' · v' + item.version : '') }))}
        onChange={team_id => onChange({ ...draft, team_id, delivery: delivery && {...delivery,team:undefined,agents:undefined} })}/>
      {delivery?.team && teams.some(t => t.id === delivery.team?.id) &&
        <Button type="text" size="small" onClick={() => onChange({...draft, delivery:{...delivery,team:undefined,agents:undefined}})}>改用团队库最新成员与指令</Button>}
    </Form.Item>
    {team && <TeamRoster detailed ids={team.agent_ids} agents={[...delivery?.agents ?? [], ...agents]}/>}
  </Form>
}

const formatCardinality = (code?: string) => ({
  many_to_many: '多对多',
  many_to_one: '多对一',
  one_to_many: '一对多',
  one_to_one: '一对一',
}[code ?? ''] ?? code ?? '未注明')

function PublishedSceneData({ sceneId, revision, inline, runs, draft }: { draft:Scene; sceneId: string; revision: string; inline: boolean; runs: Run[] }) {
  const [snapshot, setSnapshot] = useState<SceneSnapshot>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    api.snapshot(sceneId, revision, controller.signal).then(data => {
      if (controller.signal.aborted) return
      if (data.scene.id !== sceneId || data.scene.revision !== revision) throw new Error('返回的快照与所选场景版本不一致')
      setSnapshot(data)
    }).catch(reason => { if (!controller.signal.aborted) setError(errorText(reason)) })
    return () => controller.abort()
  }, [sceneId, revision, attempt])
  if (error) return <ErrorBanner action={<Button size="mini" onClick={() => setAttempt(value => value + 1)}>重试</Button>}>{error}</ErrorBanner>
  if (!snapshot) return <Panel><Spin/> 正在读取已发布版本</Panel>
  return <>
    {inline && <SceneExecution snapshot={snapshot} draft={draft} runs={runs}/>}
    <SnapshotBrowser snapshot={snapshot} inline={inline} runs={runs}/>
  </>
}

function SnapshotBrowser({ snapshot, inline, runs }: { snapshot: SceneSnapshot; inline: boolean; runs: Run[] }) {
  const [typeId, setTypeId] = useState('')
  const [graphScope, setGraphScope] = useState<'nearby' | 'all'>('nearby')
  const [objectId, setObjectId] = useState('')
  const [linkId, setLinkId] = useState('')
  const [filter, setFilter] = useState('')
  const types = useMemo(() => new Map(snapshot.models.flatMap(model => model.objects ?? []).map(type => [type.id, type])), [snapshot.models])
  const linkTypes = useMemo(() => new Map(snapshot.models.flatMap(model => model.links ?? []).map(link => [link.id, link])), [snapshot.models])
  const activeType = types.get(typeId) ?? types.get(snapshot.metrics[0]?.object_type) ?? types.values().next().value
  const activeLink = linkTypes.get(linkId)
  const graphEdges = [...linkTypes.values()].filter(link =>
    graphScope === 'all' || link.source === activeType?.id || link.target === activeType?.id)
  const graphTypeIds = new Set([activeType?.id, ...graphEdges.flatMap(edge => [edge.source, edge.target])])
  const graphTypes = [...types.values()].filter(type => graphScope === 'all' || graphTypeIds.has(type.id))
  const instanceNames = useMemo(() => new Map(snapshot.objects.map(row => [row.id, row.name])), [snapshot.objects])
  const instanceCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const row of snapshot.objects) counts.set(row.type, (counts.get(row.type) ?? 0) + 1)
    return counts
  }, [snapshot.objects])
  const activeLinkRows = activeLink ? snapshot.links.filter(link => link.type === activeLink.id) : []
  const activeObject = snapshot.objects.find(object => object.id === objectId)
  const normalizedFilter = filter.trim().toLowerCase()
  const visibleObjects = snapshot.objects.filter(object => object.type === activeType?.id &&
    (!normalizedFilter || [object.id, object.name, ...Object.values(object.properties).filter(value => typeof value === 'string')]
      .some(value => String(value).toLowerCase().includes(normalizedFilter))))

  const selectType = (id: string) => {
    setTypeId(id)
    setFilter('')
  }

  return <Panel title={inline ? '场景数据' : snapshot.scene.name} extra={<SceneAppLink scene={snapshot.scene} runs={runs}/>}>
    <p className="model-census"><b>{types.size} 种对象类型</b><b>{linkTypes.size} 种关系类型</b><span>{snapshot.objects.length} 条对象记录</span><span>{snapshot.links.length} 条关联记录</span><span>{snapshot.metrics.length} 项指标</span></p>
    <Tabs defaultActiveTab="instances">
      <Tabs.TabPane key="models" title="发布模型">
        <div className="graph-meta">{snapshot.models.map(model => <Tag key={model.id}>{model.name} · {model.revision}</Tag>)}</div>
        <div className="graph-controls">
          <Select aria-label="定位对象类型" showSearch value={activeType?.id} onChange={selectType}
            options={[...types.values()].map(type => ({ value: type.id, label: type.name }))}/>
          <div className="graph-scope" role="group" aria-label="关系图范围">
            <button type="button" aria-pressed={graphScope === 'nearby'} onClick={() => setGraphScope('nearby')}>直接关系</button>
            <button type="button" aria-pressed={graphScope === 'all'} onClick={() => setGraphScope('all')}>完整模型</button>
          </div>
        </div>
        <DependencyGraph label="领域模型关系图" selected={activeType?.id} onNode={selectType} onEdge={setLinkId} showLabels
          nodes={graphTypes.map(type => ({ id: type.id, title: type.name, subtitle: `${type.fields?.length ?? 0} 个字段 · ${instanceCounts.get(type.id) ?? 0} 条记录` }))}
          edges={graphEdges.map(link => ({ ...link, label: link.name }))}/>
        {activeType && <TypeFields type={activeType}/>}
      </Tabs.TabPane>
      <Tabs.TabPane key="instances" title="对象实例">
        <div className="toolbar instance-toolbar">
          <Select aria-label="对象类型" value={activeType?.id} onChange={selectType}
            options={[...types.values()].map(type => ({ value: type.id, label: type.name }))}/>
          <Input allowClear prefix={<IconSearch/>} placeholder="搜索实例名称、编码或字段值" aria-label="搜索对象" value={filter} onChange={setFilter}/>
        </div>
        <InstanceTable fields={activeType?.fields ?? []} objects={visibleObjects} onOpen={setObjectId}/>
      </Tabs.TabPane>
      <Tabs.TabPane key="metrics" title="预置指标">
        <MetricPanel snapshot={snapshot} linkTypes={linkTypes} openObject={setObjectId}/>
      </Tabs.TabPane>
    </Tabs>
    <Drawer title="链接详情" visible={Boolean(linkId)} width="min(100vw, 522px)" footer={null} onCancel={() => setLinkId('')}>
      {activeLink && <>
        <h3>{activeLink.name}</h3>
        <Descriptions column={1} data={[
          { label: '关联起点', value: types.get(activeLink.source)?.name ?? activeLink.source },
          { label: '关联终点', value: types.get(activeLink.target)?.name ?? activeLink.target },
          { label: '关系基数', value: formatCardinality(activeLink.cardinality) },
        ]}/>
        <h4>关联记录（{activeLinkRows.length}）</h4>
        <Table rowKey="id" size="small" data={activeLinkRows} pagination={{ pageSize: 8, showTotal: true }}
          columns={(['source', 'target'] as const).map(key => ({ title: key === 'source' ? '起点对象' : '终点对象',
            render: (_, row: OntologyLink) => <button className="text-button" onClick={() => { setLinkId(''); setObjectId(row[key]) }}>
              {instanceNames.get(row[key]) ?? row[key]}</button> }))}/>
      </>}
    </Drawer>
    <Drawer title={activeObject?.name ?? '实例详情'} visible={Boolean(activeObject)} width="min(100vw, 630px)" footer={null} onCancel={() => setObjectId('')}>
      {activeObject && <ObjectDrawer key={activeObject.id} snapshot={snapshot} object={activeObject} type={types.get(activeObject.type)}
        linkTypes={linkTypes} onOpen={setObjectId}/>}
    </Drawer>
  </Panel>
}

function SceneAppLink({ scene, runs }: { scene: Scene; runs: Run[] }) {
  const url = latestSceneApplication(scene, runs)
  const match = url && runs.find(run=>run.scene_id===scene.id&&run.demo_url===url&&run.scene_revision===scene.revision)
  return match ? <a href={applicationLink('run',scene.id,match.id)}>打开研发应用 ↗</a> : null
}

function TypeFields({ type }: { type: OntologyObjectType }) {
  return <div className="type-fields">
    <h4>{type.name}</h4>
    {type.description && <p>{type.description}</p>}
    <Table rowKey="name" size="small" pagination={false} data={type.fields ?? []} columns={[
      { title: '字段', render: (_, field) => field.label || field.name },
      { title: '编码', dataIndex: 'name' },
      { title: '类型', dataIndex: 'type' },
      { title: '单位', render: (_, field) => field.unit || '—' },
      { title: '必填', render: (_, field) => field.required ? '是' : '否' },
    ]}/>
  </div>
}

function InstanceTable({ fields, objects, onOpen }: {
  fields: OntologyObjectType['fields']; objects: OntologyObject[]; onOpen: (id: string) => void
}) {
  // Show each declared property in its own read-only column.
  const columns = [
    { title: '对象', width: 190, render: (_: unknown, object: OntologyObject) =>
      <button className="text-button" onClick={() => onOpen(object.id)}>{object.name}</button> },
    ...fields.map(field => ({
      title: field.unit ? `${field.label || field.name}（${field.unit}）` : field.label || field.name,
      width: 155,
      render: (_: unknown, object: OntologyObject) => <Value value={object.properties[field.name]}/>,
    })),
  ]
  return <Table rowKey="id" columns={columns} data={objects} scroll={{ x: Math.max(520, 190 + 155 * fields.length) }}
    size="small" pagination={{ pageSize: 12, showTotal: true }} noDataElement={<Empty>没有符合筛选条件的实例</Empty>}/>
}

function ObjectDrawer({ snapshot, object, type, linkTypes, onOpen }: {
  snapshot: SceneSnapshot; object: OntologyObject; type?: OntologyObjectType;
  linkTypes: Map<string, OntologyLinkType>; onOpen: (id: string) => void
}) {
  const [related, setRelated] = useState<{ links: OntologyLink[]; objects: OntologyObject[] }>()
  const [relatedError, setRelatedError] = useState('')
  const [reviewSource, setReviewSource] = useState('')
  const [conclusion, setConclusion] = useState('')
  const [reviews, setReviews] = useState<EvidenceReview[]>([])
  const [reviewsError, setReviewsError] = useState('')
  const [reviewRevision, setReviewRevision] = useState(0)
  const [saving, setSaving] = useState(false)
  const command = useRef<{ key: string; id: string }>()
  const labels = Object.fromEntries((type?.fields ?? []).map(field => [field.name, field.label ?? field.name]))
  useEffect(() => {
    const controller = new AbortController()
    api.related(snapshot.scene.id, object.id, snapshot.scene.revision, controller.signal)
      .then(setRelated).catch(error => { if (!controller.signal.aborted) setRelatedError(errorText(error)) })
    return () => controller.abort()
  }, [snapshot.scene.id, snapshot.scene.revision, object.id])
  useEffect(() => {
    const controller = new AbortController()
    api.reviews(snapshot.scene.id, snapshot.scene.revision, controller.signal)
      .then(items => {
        setReviews((items ?? []).filter(item => item.properties.object_id === object.id))
        setReviewsError('')
      })
      .catch(error => { if (!controller.signal.aborted) setReviewsError(errorText(error)) })
    return () => controller.abort()
  }, [snapshot.scene.id, snapshot.scene.revision, object.id, reviewRevision])

  const knownObjects = new Map([...snapshot.objects, ...related?.objects ?? []].map(item => [item.id, item]))
  const neighbors = (related?.links ?? []).flatMap(link => {
    const other = knownObjects.get(link.source === object.id ? link.target : link.source)
    return other ? [{ link, other }] : []
  })
  const sourceEntries = [object, ...neighbors.map(item => item.other)].flatMap(item => [
    ...(item.source_refs ?? []),
    ...Object.entries(item.properties).filter(([key]) => /source|url/i.test(key)).map(([, value]) => value),
  ]).flatMap(value => Array.isArray(value) ? value : [value]).flatMap(value => {
    if (typeof value === 'string' && publicUrl(value)) return [{ url: value, label: value }]
    if (value && typeof value === 'object' && 'url' in value && typeof value.url === 'string' && publicUrl(value.url)) {
      return [{ url: value.url, label: 'title' in value && typeof value.title === 'string' ? value.title : value.url }]
    }
    return []
  })
  const sourceOptions = [...new Map(sourceEntries.map(source => [source.url, source])).values()]

  const submit = async () => {
    const key = JSON.stringify([object.id, reviewSource, conclusion.trim()])
    if (command.current?.key !== key) {
      const bytes = crypto.getRandomValues(new Uint8Array(16))
      command.current = { key, id: Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('') }
    }
    setSaving(true)
    try {
      await api.review(snapshot.scene.id, command.current.id, {
        object_id: object.id, source_ref: reviewSource, conclusion: conclusion.trim(), revision: snapshot.scene.revision,
      })
      setConclusion('')
      setReviewRevision(previous => previous + 1)
      Message.success('核验结论已登记')
    } catch (error) {
      Message.error(errorText(error))
    } finally {
      setSaving(false)
    }
  }

  return <>
    <div className="selected-object-meta"><Tag>{type?.name ?? object.type}</Tag><code>{object.id}</code></div>
    <Fields values={object.properties} labels={labels}/>
    <div className="detail-section">
      <h4>关联对象</h4>
      {relatedError && <ErrorBanner>{relatedError}</ErrorBanner>}
      {!related && !relatedError && <Spin/>}
      {related && !neighbors.length && <Empty>当前对象没有已绑定的关系</Empty>}
      {neighbors.length > 0 && <ul className="related-list">
        {neighbors.map(({ link, other }) => <li key={link.id}>
          <small>{linkTypes.get(link.type)?.name ?? link.type}</small>
          <button className="text-button" onClick={() => onOpen(other.id)}>{other.name}</button>
        </li>)}
      </ul>}
    </div>
    {sourceOptions.length > 0 && <div className="detail-section">
      <h4>原始资料</h4>
      <ul className="source-list">{sourceOptions.map(source => <li key={source.url}>
        <a href={source.url} target="_blank" rel="noreferrer">{source.label}</a>
      </li>)}</ul>
      <Form layout="vertical">
        <Form.Item label="核验来源">
          <Select options={sourceOptions.map(source => ({ value: source.url, label: source.label }))} value={reviewSource || undefined} onChange={setReviewSource}/>
        </Form.Item>
        <Form.Item label="核验结论">
          <Input.TextArea rows={2} maxLength={150} value={conclusion} onChange={setConclusion}/>
        </Form.Item>
        <Button loading={saving} disabled={!reviewSource || !conclusion.trim()} onClick={() => void submit()}>登记核验结论</Button>
      </Form>
    </div>}
    {reviewsError && <ErrorBanner>{reviewsError}</ErrorBanner>}
    {!!reviews.length && <section className="detail-section">
      <h4>已登记的核验结论</h4>
      <ul className="related-list">{reviews.map(review => <li key={review.command_id}>
        <small>{new Date(review.created_at).toLocaleString('zh-CN')}</small>
        <span>{review.properties.conclusion}</span>
        <Value value={review.properties.source_ref}/>
      </li>)}</ul>
    </section>}
    <Raw value={object}/>
  </>
}

function MetricPanel({ snapshot, linkTypes, openObject }: {
  snapshot: SceneSnapshot; linkTypes: Map<string, OntologyLinkType>; openObject: (id: string) => void
}) {
  const [metricId, setMetricId] = useState('')
  const [groupId, setGroupId] = useState('')
  const [result, setResult] = useState<MetricResult>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const metric = snapshot.metrics.find(item => item.id === metricId) ?? snapshot.metrics[0]
  const groupLink = metric?.group_link_type ? linkTypes.get(metric.group_link_type) : undefined
  const groupType = groupLink?.source === metric?.object_type ? groupLink?.target : groupLink?.source
  const groupOptions = groupType ? snapshot.objects.filter(object => object.type === groupType) : []
  const objectNames = new Map(snapshot.objects.map(object => [object.id, object.name]))

  useEffect(() => {
    if (!metric) return
    const controller = new AbortController()
    setLoading(true)
    setResult(undefined)
    setError('')
    api.metric(snapshot.scene.id, metric.id, snapshot.scene.revision, groupId || undefined, controller.signal)
      .then(setResult)
      .catch(err => { if (!controller.signal.aborted) setError(errorText(err)) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [snapshot.scene.id, snapshot.scene.revision, metric?.id, groupId])

  if (!metric) return <Empty>当前场景没有启用指标</Empty>
  return <>
    <div className="toolbar instance-toolbar">
      <Select aria-label="指标" value={metric.id} onChange={id => { setMetricId(id); setGroupId('') }}
        options={snapshot.metrics.map(item => ({ value: item.id, label: item.name }))}/>
      {groupOptions.length > 0 && <Select aria-label="按关联对象查询" placeholder="全部关联对象" allowClear showSearch
        value={groupId || undefined} onChange={id => setGroupId(id || '')}
        options={groupOptions.map(object => ({ value: object.id, label: object.name }))}/>}
    </div>
    <MetricDefinition metric={metric}/>
    {loading && <Spin/>}
    {error && <ErrorBanner>{error}</ErrorBanner>}
    {result && <>
      <div className="metric-result">
        <span>{result.name}</span>
        <strong><Value value={result.value}/> <small>{result.unit}</small></strong>
        <small>{result.sample_count} 条计量记录 · {result.data_snapshot || snapshot.scene.data_snapshot}</small>
      </div>
      {!!result.object_refs?.length && <details className="metric-records">
        <summary>查看计量明细（{result.object_refs.length} 条）</summary>
        <ul>{result.object_refs.map(id => <li key={id}>
          <button className="text-button" onClick={() => openObject(id)} disabled={!objectNames.has(id)}>{objectNames.get(id) ?? id}</button>
        </li>)}</ul>
      </details>}
      <Raw value={result}/>
    </>}
  </>
}

function MetricDefinition({ metric }: { metric: OntologyMetric }) {
  const aggregation = { count: '计数', sum: '求和', avg: '平均值' }[metric.kind] ?? metric.kind
  return <p className="muted">{aggregation}{metric.unit && ` · 单位 ${metric.unit}`}</p>
}
