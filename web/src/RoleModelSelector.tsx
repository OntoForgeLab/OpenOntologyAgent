import { useEffect, useState } from 'react'
import { Button, Message, Select, Spin } from '@arco-design/web-react'
import { IconDown, IconUp, IconSwap, IconCheck } from '@arco-design/web-react/icon'
import { api, errorText, type Agent, type ModelProfile, type RoutingSettings, type Strategy } from './api'
import { strategyNames, strategyInput, updateChain } from './roleModels'
import './roleModels.css'

// Native modal dialogs make dropdowns mounted on document.body inert.
const popupContainer = (node: HTMLElement) => node.closest('dialog') ?? document.body
const modes = Object.keys(strategyNames) as Strategy[]
const hints = {
  smart: '服务不可用时依次切换。页面返工后同一问题仍未解决时，尝试备用模型。',
  unified: '所有角色使用同一个模型，失败时不切换。',
  custom: '为角色固定模型，未指定的角色使用全局默认模型。',
}

export function useModelStrategy() {
  const [models, setModels] = useState<ModelProfile[]>([])
  const [settings, setSettings] = useState<RoutingSettings>()
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    Promise.all([api.modelProfiles(signal), api.routing(signal)]).then(([items, routing]) => {
      if (!signal.aborted) { setModels(items); setSettings(routing) }
    }).catch(reason => { if (!signal.aborted) setError(errorText(reason)) })
    return () => controller.abort()
  }, [reload])
  function retry() { setError(''); setSettings(undefined); setReload(n => n + 1) }
  function input(roles?: string[]) {
    if (!settings) throw new Error('请先加载模型策略')
    return strategyInput(settings, roles)
  }
  return { models, settings, setSettings, input, error, retry }
}

type State = ReturnType<typeof useModelStrategy>

function Loading({state}: {state: State}) {
  return state.error ? <div role="alert">模型策略读取失败 · {state.error}
    <Button size="mini" onClick={state.retry}>重试</Button></div> : <Spin tip="加载模型策略"/>
}

function ModelChoice({models, label, value, disabled, fallback, onChange}: {
  models: ModelProfile[]; label: string; value?: string; disabled?: boolean
  fallback?: string; onChange: (value: string) => void
}) {
  return <Select getPopupContainer={popupContainer} aria-label={label} value={value || ''} disabled={disabled}
    options={[...(fallback ? [{value:'', label:fallback}] : []), ...models.map(m => ({value:m.id, label:m.name}))]}
    onChange={onChange}/>
}

function Assignments({state, mode, roles, agents, disabled, manage}: {
  state: State; mode: Strategy; roles: string[]; agents: Agent[]; disabled?: boolean; manage?: boolean
}) {
  const {models, settings, setSettings} = state
  if (!settings) return null
  const fallback = models.find(m => m.is_default)?.name ?? '全局默认'
  const name = (id?: string) => id ? models.find(m => m.id === id)?.name ?? id : fallback
  if (mode === 'unified') return <div className="routing-unified">
    <span>使用模型</span>
    <ModelChoice label="统一使用的模型" value={settings.unified_model ?? (manage ? '' : models.find(m => m.is_default)?.id)} models={models}
      disabled={disabled} fallback={manage ? '跟随默认 · ' + fallback : undefined}
      onChange={id => setSettings({...settings, unified_model:id || null})}/>
  </div>
  const smart = mode === 'smart'
  const defaultId = models.find(m => m.is_default)?.id
  const inherited = defaultId && settings.default_backups?.length
    ? [defaultId,...settings.default_backups.filter(id => id !== defaultId)].slice(0,4) : []
  return <div className="routing-table-wrap"><table className="routing-table">
    <thead><tr><th>角色</th><th>{smart ? '首选模型' : '指定模型'}</th>
      {smart && (manage ? <><th>备用模型 1</th><th>备用模型 2</th><th>备用模型 3</th></> : <th>备用顺序</th>)}</tr></thead>
    <tbody>{roles.map(role => {
      const title = agents.find(agent => agent.id === role)?.name ?? role
      const chain = settings.chains[role] ?? inherited
      return <tr key={role}><th scope="row">{title}</th>
        {!smart ? <td><ModelChoice label={title + '指定模型'} models={models} disabled={disabled}
          value={settings.custom[role]} fallback={'默认 · ' + fallback}
          onChange={id => {
            const custom = {...settings.custom}
            if (id) custom[role] = id
            else delete custom[role]
            setSettings({...settings, custom})
          }}/></td>
        : manage ? [0,1,2,3].map(i => <td key={i}>
          <ModelChoice label={title + ['首选模型','备用模型 1','备用模型 2','备用模型 3'][i]} value={i || settings.chains[role] ? chain[i] : undefined}
            models={models.filter(m => i < chain.length || !chain.includes(m.id))}
            disabled={disabled || i > chain.length} fallback={i ? '无' : '默认 · ' + fallback}
            onChange={id => setSettings({...settings,chains:updateChain({...settings.chains,[role]:chain},role,i,id)})}/>
        </td>) : <><td>{name(chain[0])}</td><td>{chain.slice(1).map(name).join(' → ') || '—'}</td></>}
      </tr>
    })}</tbody>
  </table></div>
}

export function RoleModelSelector({state, roles, agents, disabled}: {
  state: State; roles: string[]; agents: Agent[]; disabled?: boolean
}) {
  const [expanded, setExpanded] = useState(false)
  const {models, settings, setSettings} = state
  if (!settings) return <Loading state={state}/>
  const mode = settings.default_mode
  return <section className="routing-picker" aria-label="模型策略">
    <div className="routing-bar">
      <span><IconSwap/> 模型策略</span>
      <Select getPopupContainer={popupContainer} aria-label="选择模型策略" disabled={disabled} value={mode}
        options={modes.map(value => ({value,label:strategyNames[value]}))}
        onChange={value => { setSettings({...settings, default_mode:value}); setExpanded(value === 'custom') }}/>
      {mode !== 'unified' && <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {expanded ? <>收起 <IconUp/></> : <>查看配置 <IconDown/></>}</button>}
    </div>
    <p>{hints[mode]}</p>
    {(expanded || mode === 'unified') && <Assignments
      state={state} mode={mode}
      roles={roles} agents={agents} disabled={disabled}/>}
  </section>
}

export function RoutingEditor({agents, close}: {agents: Agent[]; close: () => void}) {
  const state = useModelStrategy()
  const {settings, setSettings} = state
  const [tab, setTab] = useState<Strategy>()
  const [saving, setSaving] = useState(false)
  const [error,setError] = useState('')
  if (!settings) return <Loading state={state}/>
  const mode = tab ?? settings.default_mode
  const editing = {...settings, default_mode:mode}
  const roles = [...new Set([...Object.keys(settings.chains), ...agents.map(a=>a.id), ...Object.keys(settings.custom)])]
  async function save() {
    if (!settings || saving) return
    setSaving(true)
    setError('')
    try {
      await api.saveRouting(settings)
      Message.success('模型调度策略已保存，仅对新任务生效')
      close()
    } catch (reason) { setError(errorText(reason)) }
    finally { setSaving(false) }
  }
  return <section className="routing-editor">
    <div className="routing-tabs">{modes.map(m => <button type="button" key={m}
      aria-pressed={mode === m} onClick={()=>setTab(m)}>
      {strategyNames[m]}{settings.default_mode === m && <small>默认</small>}
    </button>)}</div>
    <div className="routing-description"><p>{hints[mode]}</p>
      {settings.default_mode !== mode && <Button disabled={saving} size="small"
        onClick={() => setSettings(editing)}>设为新任务默认</Button>}
    </div>
    <Assignments state={state} mode={mode} roles={roles} agents={agents} manage disabled={saving}/>
    {error && <p role="alert">{error}</p>}
    <div className="routing-actions"><span>新任务默认 · {strategyNames[settings.default_mode]}</span>
      <Button disabled={saving} onClick={close}>取消</Button>
      <Button type="primary" icon={<IconCheck/>} loading={saving} onClick={save}>保存策略</Button>
    </div>
  </section>
}
