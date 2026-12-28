import { useEffect, useState } from 'react'
import { Button, Checkbox, Form, Input, InputNumber, Message, Select, Spin, Tag } from '@arco-design/web-react'
import { IconArrowLeft, IconCheckCircle, IconEdit, IconExperiment, IconPlus, IconRobot } from '@arco-design/web-react/icon'
import { api, errorText, type Agent, type Scene, type ModelParameters, type ModelProfile, type ModelSettingsInput, type ModelThinkingMode } from './api'
import { Empty, ErrorBanner, Panel } from './components'
import { RoutingEditor } from './RoleModelSelector'
import './models.css'

const thinkingModes: Record<ModelThinkingMode, string> = {
  default: '沿用模型服务设置', disabled: '关闭思考', enabled: '启用思考',
}

const initialSettings: ModelParameters = {
  name: '', model_name: '', base_url: '', temperature: 0.1, max_tokens: 32768,
  timeout_seconds: 600, thinking_mode: 'default',
}

function ModelForm({ model, onCancel, onSaved }: {
  model?: ModelProfile; onCancel: () => void; onSaved: (value: ModelProfile) => void
}) {
  const [draft, setDraft] = useState<ModelParameters>(model ?? initialSettings)
  const [apiKey, setApiKey] = useState('')
  const [clearKey, setClearKey] = useState(false)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const addressChanged = !!model && draft.base_url.trim().replace(/\/+$/, '') !== model.base_url.replace(/\/+$/, '')
  const needsKeyChoice = model?.has_api_key && addressChanged
  const patch = (fields: Partial<ModelParameters>) => setDraft(current => ({ ...current, ...fields }))

  async function save() {
    if (saving) return
    const { name, base_url, model_name, temperature, max_tokens, timeout_seconds, thinking_mode } = draft
    if (!name.trim() || !model_name.trim() || !base_url.trim()) {
      setError('请填写配置名称、模型服务地址和请求模型名。')
      return
    }
    try {
      const url = new URL(base_url.trim())
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) throw new Error()
    } catch {
      setError('请输入完整的 HTTP 或 HTTPS 服务地址。API 密钥请填写在密钥栏中。')
      return
    }
    if (![temperature, max_tokens, timeout_seconds].every(Number.isFinite)) {
      setError('请填写温度、最大输出 Token 数和请求超时。')
      return
    }
    if (needsKeyChoice && !clearKey && !apiKey.trim()) {
      setError('服务地址已变更，请填写新地址的 API 密钥或勾选免密接入。')
      return
    }
    const definition: ModelSettingsInput = {
      name: name.trim(), model_name: model_name.trim(), base_url: base_url.trim(),
      temperature, max_tokens, timeout_seconds, thinking_mode,
    }
    if (model) definition.version = model.version
    if (clearKey && model?.has_api_key) definition.api_key = ''
    else if (apiKey.trim()) definition.api_key = apiKey.trim()

    setSaving(true)
    setError('')
    try {
      const saved = await api.saveModelProfile(definition, model?.id)
      setApiKey('')
      onSaved(saved)
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setSaving(false)
    }
  }

  return <div className="page models-page">
    <Button type="text" className="models-back" onClick={onCancel} disabled={saving} icon={<IconArrowLeft/>}>大模型管理</Button>
    <div className="page-actions"><h2>{model ? '编辑模型配置' : '新增模型配置'}</h2></div>
    <Form layout="vertical" autoComplete="off" onSubmit={() => void save()}>
      <div className="model-form-grid">
        <Panel title="服务接入">
          <Form.Item label="配置名称" required><Input aria-label="配置名称" maxLength={100} placeholder="例如 Qwen 研发模型"
            value={draft.name} onChange={name => patch({ name })}/></Form.Item>
          <Form.Item label="服务地址" required extra="填写兼容 Chat Completions 的 API 基础地址。">
            <Input aria-label="服务地址" placeholder="https://gateway.example.com/v1" value={draft.base_url}
              onChange={base_url => patch({ base_url })}/>
          </Form.Item>
          <Form.Item label="请求模型名" required extra="发送请求时使用的 model 值，以网关登记的名称为准。">
            <Input aria-label="请求模型名" maxLength={200} value={draft.model_name} onChange={model_name => patch({ model_name })}/>
          </Form.Item>
          <Form.Item label="API 密钥" extra={model?.has_api_key ? (addressChanged ? '新地址需要重新选择认证方式。' : '留空沿用已保存的密钥。') : '支持免密访问的服务可留空。'}>
            <Input type="password" aria-label="API 密钥" autoComplete="new-password" spellCheck={false}
              disabled={clearKey} value={apiKey} placeholder={model?.has_api_key && !addressChanged ? '已配置' : '输入 API 密钥'}
              onChange={setApiKey}/>
          </Form.Item>
          {model?.has_api_key && <Checkbox checked={clearKey} onChange={value => { setClearKey(value); if (value) setApiKey('') }}>改为免密接入</Checkbox>}
        </Panel>
        <Panel title="请求参数">
          <Form.Item label="温度" required><InputNumber aria-label="温度" value={draft.temperature} min={0} max={2} step={0.1}
            onChange={temperature => patch({ temperature })}/></Form.Item>
          <Form.Item label="最大输出 Token 数" required><InputNumber aria-label="最大输出 Token 数" value={draft.max_tokens} min={1} max={131072} precision={0}
            onChange={max_tokens => patch({ max_tokens })}/></Form.Item>
          <Form.Item label="请求超时（秒）" required><InputNumber aria-label="请求超时（秒）" value={draft.timeout_seconds} min={1} max={3600} precision={0}
            onChange={timeout_seconds => patch({ timeout_seconds })}/></Form.Item>
          <Form.Item label="思考模式"><Select aria-label="思考模式" value={draft.thinking_mode}
            options={Object.entries(thinkingModes).map(([value, label]) => ({ value, label }))}
            onChange={thinking_mode => patch({ thinking_mode })}/></Form.Item>
        </Panel>
      </div>
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <div className="model-form-actions"><Button onClick={onCancel} disabled={saving}>取消</Button>
        <Button type="primary" htmlType="submit" loading={saving}>保存配置</Button></div>
    </Form>
  </div>
}

type ConnectionResult = { version: number; ok: boolean; message: string }

export function Models({agents,scenes}: {agents: Agent[]; scenes: Scene[]}) {
  const [routing, setRouting] = useState(false)
  const [profiles, setProfiles] = useState<ModelProfile[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [selectedId, setSelectedId] = useState('')
  const [editor, setEditor] = useState<{ model?: ModelProfile }>()
  const [settingDefault, setSettingDefault] = useState(false)
  const [testing, setTesting] = useState<string>()
  const [results, setResults] = useState<Record<string, ConnectionResult>>({})
  const selected = profiles.find(profile => profile.id === selectedId) ?? profiles.find(profile => profile.is_default) ?? profiles[0]
  const result = selected && results[selected.id]?.version === selected.version ? results[selected.id] : undefined

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setLoadError('')
    api.modelProfiles(controller.signal).then(profiles => {
      if (!controller.signal.aborted) setProfiles(profiles)
    }).catch(reason => { if (!controller.signal.aborted) setLoadError(errorText(reason)) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [refresh])

  function saved(profile: ModelProfile) {
    setProfiles(current => current.some(item => item.id === profile.id)
      ? current.map(item => item.id === profile.id ? profile : item) : [...current, profile])
    setSelectedId(profile.id)
    setEditor(undefined)
    Message.success('模型配置已保存')
  }

  async function setDefault(profile: ModelProfile) {
    setSettingDefault(true)
    try {
      const changed = await api.setDefaultModel(profile.id)
      setProfiles(current => current.map(item => item.id === changed.id ? changed : { ...item, is_default: false }))
      Message.success('默认模型已更新')
    } catch (reason) {
      Message.error(errorText(reason))
    } finally {
      setSettingDefault(false)
    }
  }

  async function test(profile: ModelProfile) {
    setTesting(profile.id)
    let value: ConnectionResult
    try {
      const response = await api.testModel(profile.id)
      value = { version: profile.version, ok: response.ok, message: response.ok ? '连接成功 · ' + response.latency_ms + ' ms' : '连接测试失败' }
    } catch (reason) {
      value = { version: profile.version, ok: false, message: errorText(reason) }
    } finally {
      setTesting(undefined)
    }
    setResults(current => ({ ...current, [profile.id]: value }))
  }

  if (routing) {
    const members = [...agents, ...scenes.flatMap(s => s.delivery?.agents ?? [])]
    const roles = new Map(members.map(a => [a.id,a]))
    return <div className="page models-page">
      <Button type="text" className="models-back" icon={<IconArrowLeft/>} onClick={()=>setRouting(false)}>大模型管理</Button>
      <div className="page-actions"><div><h2>模型调度策略</h2><p>设置新任务使用的模型。已创建的任务保留原配置。</p></div></div>
      <RoutingEditor agents={[...roles.values()]} close={()=>setRouting(false)}/>
    </div>
  }
  if (editor) return <ModelForm model={editor.model} onSaved={saved} onCancel={() => { setEditor(undefined); setRefresh(n => n + 1) }}/>
  return <div className="page models-page">
    <div className="page-actions">
      <div><h2>大模型管理</h2><p>管理模型连接、角色分配和备用顺序。</p></div>
      <div className="toolbar">
        <Button onClick={()=>setRouting(true)}>模型调度策略</Button>
        <Button type="primary" icon={<IconPlus/>} onClick={() => setEditor({})}>新增模型</Button>
      </div>
    </div>
    {loading ? <div className="loading"><Spin/> 正在读取模型配置</div> : loadError
      ? <ErrorBanner action={<Button size="mini" onClick={() => setRefresh(n => n + 1)}>重试</Button>}>{loadError}</ErrorBanner>
      : !selected ? <Panel><Empty>暂无模型配置</Empty></Panel>
      : <div className="model-workspace">
        <Panel title="模型列表" className="model-catalog">
          {profiles.map(profile => <button type="button" key={profile.id} className="model-option"
            aria-pressed={profile.id === selected.id} onClick={() => setSelectedId(profile.id)}>
            <IconRobot aria-hidden="true"/><span><strong>{profile.name}</strong><code>{profile.model_name === 'model' ? thinkingModes[profile.thinking_mode] : profile.model_name}</code></span>
            {profile.is_default && <Tag color="arcoblue">默认</Tag>}</button>)}
        </Panel>
        <Panel className="model-detail">
          <div className="model-detail-head">
            <div><h3>{selected.name}</h3><span>配置版本 {selected.version}</span></div>
            <Button icon={<IconEdit/>} disabled={settingDefault} onClick={() => setEditor({ model: selected })}>编辑配置</Button>
          </div>
          <h4>服务接入</h4>
          <dl className="model-facts"><dt>服务地址</dt><dd><code>{selected.base_url}</code></dd>
            <dt>请求模型名</dt><dd><code>{selected.model_name}</code></dd>
            <dt>API 密钥</dt><dd>{selected.has_api_key ? '已配置' : '未配置'}</dd></dl>
          <h4>请求参数</h4>
          <dl className="model-facts model-parameters"><dt>温度</dt><dd>{selected.temperature}</dd>
            <dt>最大输出 Token 数</dt><dd>{selected.max_tokens.toLocaleString()}</dd>
            <dt>请求超时</dt><dd>{selected.timeout_seconds} 秒</dd>
            <dt>思考模式</dt><dd>{thinkingModes[selected.thinking_mode]}</dd></dl>
          <div className="model-operations">
            <Button icon={<IconExperiment/>} loading={testing === selected.id} disabled={!!testing && testing !== selected.id}
              onClick={() => void test(selected)}>测试连接</Button>
            {!selected.is_default && <Button type="primary" loading={settingDefault} onClick={() => void setDefault(selected)}>设为默认</Button>}
            {result && testing !== selected.id && <span role="status" className={result.ok ? 'test-ok' : 'test-error'}>
              {result.ok && <IconCheckCircle/>} {result.message}</span>}
          </div>
        </Panel>
      </div>}
  </div>
}
