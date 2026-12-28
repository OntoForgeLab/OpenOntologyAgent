import { useEffect, useState } from 'react'
import { api, errorText, type OntologyFunction, type SceneSnapshot } from './api'
import { functionHref } from './functionDraft'
import { Panel } from './components'
import { ruleSource, checkRef, changedSettings } from './configuration'
import { ExperienceSummary, PolicySummary } from './DispatchEditor'
import type { Run, Scene } from './api'

export function functionOrigin(fn: OntologyFunction) {
  if (fn.origin === 'registry') return '项目内置'
  if (fn.origin === 'user') return '自定义函数'
  if (fn.origin === 'archive') return '历史版本 · 由本体服务归档'
  return '本体服务已登记'
}

export function FunctionSource({fn,expanded}: {fn: OntologyFunction;expanded?:boolean}) {
  return <details className="function-source" open={expanded}>
    <summary>查看函数参数和实现 · {fn.code}</summary>
    <p>{functionOrigin(fn)}</p>
    <p>版本 · <code>{fn.revision}</code></p>
    {fn.source_sha256 && <p>源码摘要 SHA-256 · <code>{fn.source_sha256}</code></p>}
    {fn.params?.map(param => <p key={param.code}>{param.inputType === 'input' ? '输入' : '输出'} · {param.name} <code>{param.code}</code> ({param.type})</p>)}
    {fn.input_fields?.map(field=><p key={field.code}>{field.label} · <code>{field.code}</code> · {field.type}{field.required && ' · 必填'}{field.hidden && ' · 系统参数'}</p>)}
    {Object.entries(fn.dependencies?.objects ?? {}).map(([type,fields]) => <p key={type}>依赖对象 · {type} {fields?.join('、')}</p>)}
    {Object.entries(fn.dependencies?.links ?? {}).map(([type,pair]) => <p key={type}>依赖关系 · {type} · {pair.join(' → ')}</p>)}
    <pre>{fn.content}</pre>
  </details>
}

export function SceneExecution({snapshot,draft,runs}: {snapshot: SceneSnapshot; draft:Scene; runs:Run[]}) {
  const {scene} = snapshot
  const delivery = scene.delivery
  const discussion = delivery?.discussion
  const ref = checkRef(scene)
  const changes = draft.has_changes ? changedSettings(draft, scene) : []
  const latest = runs.find(r => r.scene_id === scene.id && r.scene_revision === scene.revision)
  const [fn, setFn] = useState<OntologyFunction>()
  const [base, setBase] = useState<OntologyFunction>()
  const [error, setError] = useState('')
  useEffect(() => {
    if (!ref) return
    const controller = new AbortController()
    api.functions(controller.signal).then(rows => {
      if (controller.signal.aborted) return
      const match = rows.find(row => row.code === ref.code && row.revision === ref.revision && row.capability === scene.kind)
      if (match) {
        setFn(match)
        setBase(rows.find(item => item.code === match.base_function?.code && item.revision === match.base_function.revision))
      }
      else setError('当前本体服务缺少该版本，无法启动函数核验。')
    }).catch(err => { if (!controller.signal.aborted) setError(errorText(err)) })
    return () => controller.abort()
  }, [ref, scene.kind])
  const view = delivery?.workspace
  const model = snapshot.models.flatMap(m => m.objects).find(o => o.id === view?.object_type)
  const field = (key:string) => model?.fields.find(f => f.name === key)?.label || key
  return <Panel title="场景全景" className="scene-execution" extra={<small>已发布 · <code>{scene.revision?.slice(0,12)}</code></small>}>
    {draft.has_changes && <p className="draft-note">未发布 · {changes.join('、') || '场景配置'} 有变化。下方仍为已发布版本。</p>}
    {error && <p role="alert">{error}</p>}
    <div className="execution-grid">
      <section>
        <h4>业务对象与数据</h4>
        <p>{snapshot.models.flatMap(m => m.objects.map(o => o.name)).join('、')}</p>
        <p>关系 · {snapshot.models.flatMap(m => m.links.map(link => link.name)).join('、') || '无'}</p>
        <p>指标 · {snapshot.metrics.map(metric => metric.name).join('、') || '无'}</p>
        <small>{snapshot.objects.length} 条对象记录 · {snapshot.links.length} 条关系 · {snapshot.metrics.length} 项指标</small>
      </section>
      <section>
        <h4>发布版团队</h4>
        <p>{delivery?.team?.name || scene.team_id || '运行时选择或推荐'}{delivery?.team?.version && ' · v' + delivery.team.version}</p>
        <small>{delivery?.team?.agent_ids?.map(id => delivery?.agents?.find(a => a.id === id)?.name ?? id).join('、')}</small>
      </section>
      <section>
        <h4>场景业务规则 · {ruleSource(scene)}</h4>
        <p className="execution-rules">{scene.business_rules || '未配置场景业务规则'}</p>
        <small>作为任务说明提供给 Agent。文字本身不执行校验。</small>
      </section>
      <section>
        <h4>业务函数与强制核验</h4>
        {ref ? <>
          <p><a href={functionHref(ref)}><strong>{fn?.name || ref.code}</strong></a>{fn?.version && ' · v'+fn.version} · <code title={ref.revision}>{ref.revision.slice(0,12)}</code></p>
          {fn ? <>
            <p>{fn.description}</p>
            <small>{functionOrigin(fn)}。{delivery?.validation ? '正式结果必须通过核验，关闭协商也生效。' : '旧版绑定。新任务仍须核验，历史执行以回放为准。'}</small>
            {fn.input_fields?.some(f => !f.hidden) && <p>任务可填 · {fn.input_fields.filter(f => !f.hidden).map(f => f.label).join('、')}</p>}
            {fn.base_function && <p>内置核验仍生效 · <a href={functionHref(fn.base_function)}>{base?.name ?? fn.base_function.code}</a></p>}
            <FunctionSource fn={fn}/>
          </> : <p role="status">{error || '读取函数定义中…'}</p>}
        </> : <p>{discussion && 'domain_focus' in discussion ? '旧版协商配置，未指定函数版本。' : '未绑定专用函数，按数据和应用验收项检查'}</p>}
        <p><a href={'#ontology/create-function/' + encodeURIComponent(scene.id)}>为此场景新建函数</a></p>
      </section>
      {delivery?.dispatch && <PolicySummary policy={delivery.dispatch} models={snapshot.models}/>}
      {delivery?.experience && <ExperienceSummary value={delivery.experience} models={snapshot.models}/>}
      <section>
        <h4>方案协商</h4>
        {discussion ? <>
          <p>{discussion.topic || '以本次任务需求为议题，专家独立确定目标。'}</p>
          <p>{discussion.criteria || '架构师比较两份提案能否共存。出现分歧时按任务设置裁决。'}</p>
        </> : <p>本场景未配置方案协商。</p>}
      </section>
      <section>
        <h4>交付验收</h4>
        {delivery?.acceptance?.length ? <ul>{delivery.acceptance.map((item,i) => <li key={i}>{item}</li>)}</ul> : <p>暂无验收说明</p>}
        <small>{view ? view.title + ' · ' + view.cases.length + ' 个场景用例' : '按业务能力执行专用浏览器检查'}</small>
      </section>
    </div>
    {latest && <p>最近一次运行 · <a href={'#tasks/runs/' + encodeURIComponent(latest.id) + '/replay'}>查看当时的核验记录与结果</a></p>}
    {view && <details className="execution-cases">
      <summary>查看交互与验收用例 · {view.title}</summary>
      <p>{model?.name ?? view.object_type} · {view.columns.map(field).join('、')}</p>
      <p>{[view.filters?.length && '筛选：' + view.filters.map(field).join('、'), view.group_by && '分组：' + field(view.group_by),
          view.minimum_field && '最低值：' + field(view.minimum_field), view.sort_desc && '降序：' + field(view.sort_desc),
          view.totals?.length && '合计：' + view.totals.map(field).join('、')].filter(Boolean).join(' · ')}</p>
      {view.cases.map(c => <div key={c.name}>
        <strong>{c.name}</strong>
        <span>{[...Object.entries(c.filters ?? {}).map(([k,v]) => field(k) + ' = ' + v),
          c.query && '搜索「' + c.query + '」', c.minimum != null && view.minimum_field && field(view.minimum_field) + ' ≥ ' + c.minimum].filter(Boolean).join('，') || '初始视图'}</span>
        <span>预期 {c.expected_ids.length} 条{c.expected_ids.length ? ' · ' + c.expected_ids.join('、') : ''}
          {Object.entries(c.expected_totals ?? {}).map(([k,v]) => ' · ' + field(k) + '合计 ' + v)}</span>
      </div>)}
    </details>}
  </Panel>
}
