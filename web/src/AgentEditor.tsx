import { useEffect, useState } from 'react'
import { Button, Form, Input, Message, Select, Spin, Tabs } from '@arco-design/web-react'
import { IconArrowLeft } from '@arco-design/web-react/icon'
import { api, errorText, type Agent, type Tool, type PromptTemplateCatalog } from './api'
import { ErrorBanner, Panel } from './components'
import { expertProfiles, outputNames, specialtyName } from './teamConfig'

type Profile = keyof typeof expertProfiles

const variableNames: Record<string, string> = {
  requirement: '本次任务需求', business_rules: '场景业务规则', design: '上游架构设计',
  data_example: '本体数据样例', diagnostics: '测试反馈', current_source: '当前源码',
  tool_catalog: '已授权工具及参数', observations: '此前的查询和结果',
}

export function AgentEditor({ agent, tools, toolsError, specialties, onSaved }: {
  agent?: Agent; tools?: Tool[]; toolsError: string; specialties: string[]; onSaved: (saved: Agent) => void
}) {
  const [draft, setDraft] = useState<Agent>(() => agent ? { ...agent } : {
    id: 'expert-' + crypto.randomUUID().slice(0, 8), name: '', instructions: expertProfiles.DomainContract.instructions,
    tools: expertProfiles.DomainContract.tools, outputs: ['DomainContract'], specialties: [],
  })
  const [template, setTemplate] = useState<Profile>('DomainContract')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [catalog, setCatalog] = useState<PromptTemplateCatalog>()
  const [catalogError, setCatalogError] = useState('')
  const [reload, setReload] = useState(0)
  const outputs = draft.outputs ?? []
  const promptFields = Object.entries(catalog ?? {}).filter(([, spec]) => outputs.includes(spec.output))
  const usesModel = promptFields.length > 0
  useEffect(() => {
    let active = true
    setCatalogError('')
    api.promptTemplates().then(value => { if (active) setCatalog(value) })
      .catch(err => { if (active) setCatalogError(errorText(err)) })
    return () => { active = false }
  }, [reload])
  const back = agent ? '#agents/directory/' + agent.id : '#agents/directory'
  const patch = (fields: Partial<Agent>) => setDraft(previous => ({ ...previous, ...fields }))

  async function save() {
    if (saving) return
    if (!/^[a-z][a-z0-9-]{1,63}$/.test(draft.id)) {
      setError('编码须为 2 至 64 位，以小写字母开头，可包含数字和连字符。')
      return
    }
    if (!draft.name.trim() || !draft.instructions?.trim() || !draft.outputs?.length) {
      setError('请填写角色名称、职责与指令，并选择至少一项交付物。')
      return
    }
    setError('')
    setSaving(true)
    try {
      const { id, name, instructions, specialties, tools, outputs, version, prompt_templates } = draft
      const saved = await api.saveAgent({ id, name: name.trim(), instructions: instructions!.trim(), specialties,
        tools, outputs, version, prompt_templates }, !!agent)
      Message.success('角色配置已保存')
      onSaved(saved)
      window.location.hash = 'agents/directory/' + saved.id
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  return <div className="page agent-editor">
    <a href={back} className="agent-editor-back"><IconArrowLeft/>{agent ? '返回角色详情' : '返回角色管理'}</a>
    <div className="page-actions"><h2>{agent ? '编辑' + agent.name : '新建角色'}</h2></div>
    <Form layout="vertical" onSubmit={() => void save()}>
      <div className="agent-editor-grid">
        <Panel title="角色定义">
          {!agent && <Form.Item label="专家模板">
            <Select value={template} options={Object.entries(expertProfiles).map(([value, profile]) => ({value, label: profile.name}))}
              onChange={(value: Profile) => { setTemplate(value); patch({ instructions: expertProfiles[value].instructions,
                tools: expertProfiles[value].tools, outputs: [value] }) }}/>
          </Form.Item>}
          <Form.Item label="角色名称" required><Input aria-label="角色名称" maxLength={80} value={draft.name} onChange={name => patch({ name })}/></Form.Item>
          <Form.Item label="Agent 编码" required><Input aria-label="Agent 编码" disabled={!!agent} value={draft.id} onChange={id => patch({ id })}/></Form.Item>
          <Form.Item label="职责与指令" required extra={!catalog ? '角色参与的模型调用见下方模板。' : usesModel ? '对应阶段调用模型时，指令会加入系统消息。部分阶段仅在协商、评审或投票时执行。' : '该角色未配置模型调用阶段。'}><Input.TextArea aria-label="职责与指令" maxLength={4000} rows={6}
            value={draft.instructions ?? ''} onChange={instructions => patch({ instructions })}/></Form.Item>
        </Panel>
        <Panel title="工具与交付">
          <Form.Item label="可用工具">
            {toolsError && <ErrorBanner>{toolsError}</ErrorBanner>}
            {!tools && !toolsError && <Spin/>}
            <Select aria-label="可用工具" mode="multiple" disabled={!tools} value={draft.tools}
              options={tools?.map(tool => ({ value: tool.name, label: tool.description || tool.name }))}
              onChange={tools => patch({ tools })}/>
          </Form.Item>
          <Form.Item label="交付物" required><Select aria-label="交付物" mode="multiple" value={draft.outputs ?? []}
            options={Object.entries(outputNames).map(([value,label]) => ({value,label}))} onChange={outputs => patch({outputs})}/></Form.Item>
          <Form.Item label="领域专长" extra="团队按场景和专长推荐成员。对象、关系和数据版本由任务选用的本体场景提供。"><Select aria-label="领域专长" mode="multiple" allowCreate placeholder="选择或输入专长" value={draft.specialties ?? []}
            options={specialties.map(value => ({ value, label: specialtyName(value) }))} onChange={specialties => patch({specialties})}/></Form.Item>
        </Panel>
      </div>
      {(!catalog || usesModel) && <Panel title="模型提示词">
        {catalogError && <ErrorBanner action={<Button size="small" onClick={() => setReload(value => value + 1)}>重试</Button>}>
          {catalogError}</ErrorBanner>}
        {!catalog && !catalogError && <Spin/>}
        {promptFields.length > 0 && <Tabs key={promptFields.map(([key]) => key).join('-')}
          defaultActiveTab={promptFields[0][0]}>
          {promptFields.map(([key, spec]) => {
            const value = draft.prompt_templates?.[key] ?? spec.text
            const edit = (text: string) => patch({ prompt_templates: { ...draft.prompt_templates, [key]: text } })
            return <Tabs.TabPane key={key} title={spec.name}>
              <Form.Item label={spec.variables.length ? '用户消息模板' : '系统消息模板'}
                extra={spec.variables.length ? spec.variables.map(v => '{{' + v + '}} ' + variableNames[v]).join(' · ')
                  : '系统消息将加入角色的职责与指令。任务条件及核验要求在执行时补充。'}>
                <Input.TextArea aria-label={spec.name + '模板'} value={value} onChange={edit}
                  maxLength={32000} rows={spec.variables.length ? 9 : 3}/>
              </Form.Item>
              <Button size="small" disabled={value === spec.text} onClick={() => edit(spec.text)}>恢复此项默认值</Button>
            </Tabs.TabPane>
          })}
        </Tabs>}
      </Panel>}
      {error && <ErrorBanner>{error}</ErrorBanner>}
      <div className="agent-editor-actions"><Button href={back} disabled={saving}>取消</Button>
        <Button type="primary" htmlType="submit" loading={saving}>保存配置</Button></div>
    </Form>
  </div>
}
