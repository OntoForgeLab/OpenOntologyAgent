import { useEffect, useState } from 'react'
import { Button, Drawer, Form, Input, Message, Select, Tag } from '@arco-design/web-react'
import { IconPlus } from '@arco-design/web-react/icon'
import { api, errorText, type Agent, type Scene, type Team, type Tool } from './api'
import { Empty, Panel } from './components'
import { agentSummary, isSpecialist, missingOutputs, outputNames, specialtyName, TeamRoster } from './teamConfig'

import { AgentEditor } from './AgentEditor'
import { AgentProfile } from './AgentProfile'

type Editor = { value: Team; existing: boolean; adding?: Agent }

type AgentView = 'directory' | 'teams'

const toolLabels: Record<string, string> = {
  repo_read: '读取应用源码与验收说明', repo_apply_patch: '写入应用代码',
  repo_apply_tests: '更新验收说明', tests_run: '验证业务数据与交互', build_preview: '构建应用预览',
}

export function Teams({ view, agents, teams, scenes, agentId, agentForm, catalogAvailable, onAgentSaved, onSave, onView }: {
  agentId?: string; agentForm?: 'create' | 'edit'; catalogAvailable: boolean; onAgentSaved: (saved: Agent) => void
  view: AgentView; agents: Agent[]; teams: Team[]; scenes: Scene[]; onSave: () => Promise<void>; onView: (value: AgentView) => void
}) {
  const [editor, setEditor] = useState<Editor>()
  const [tools, setTools] = useState<Tool[]>()
  const [toolsError, setToolsError] = useState('')
  const [saving, setSaving] = useState(false)
  const base = teams.find(team => team.kind === 'base')
  const knownSpecialties = [...new Set(agents.flatMap(agent => agent.specialties || []))]
  const editableTeams = teams.filter(team => team.kind !== 'base')
  const missing = editor ? missingOutputs(editor.value.agent_ids, agents) : []

  useEffect(() => {
    let current = true
    api.tools().then(list => { if (current) setTools(list) })
      .catch(error => { if (current) setToolsError(errorText(error)) })
    return () => { current = false }
  }, [])

  const save = async () => {
    if (!editor) return
    const { value } = editor
    if (!/^[a-z][a-z0-9-]{1,63}$/.test(value.id) || !value.name.trim()) {
      Message.error('请填写名称。编码为 2 至 64 位，以小写字母开头，可包含数字和连字符。')
      return
    }
    if (!editor.value.agent_ids.length) {
      Message.error('请至少选择一位成员')
      return
    }
    setSaving(true)
    try {
      const { id, name, agent_ids, version } = editor.value
      await api.saveTeam({ id, name: name.trim(), agent_ids, version }, editor.existing)
      onView('teams')
      setEditor(undefined)
      await onSave()
      Message.success('配置已保存')
    } catch (error) {
      Message.error(errorText(error))
      if (editor.existing) await onSave()
    } finally {
      setSaving(false)
    }
  }

  const addTeam = (template = base) => setEditor({ existing: false, value: {
    id: 'team-' + crypto.randomUUID().slice(0, 8), name: '', agent_ids: [...(template?.agent_ids ?? [])],
  } })
  const assign = (member: Agent, team: Team) => setEditor({
    existing: true, adding: member, value: { ...team, agent_ids: [...new Set([...team.agent_ids, member.id])] },
  })
  const agentGroups = [
    { title: '内置研发 Agent', items: [...agents.filter(agent => agent.preset && !isSpecialist(agent))].sort((a, b) =>
      (base?.agent_ids.indexOf(a.id) ?? 0) - (base?.agent_ids.indexOf(b.id) ?? 0)) },
    { title: '内置业务专家', items: agents.filter(agent => agent.preset && isSpecialist(agent)) },
    { title: '自建专家与 Agent', items: agents.filter(agent => !agent.preset) },
  ]
  const teamGroups = [
    { title: '基础团队模板', items: teams.filter(team => team.kind === 'base') },
    { title: '场景团队', items: teams.filter(team => team.kind === 'scenario') },
    { title: '自建团队', items: teams.filter(team => !team.kind || team.kind === 'custom') },
  ]

  if (view === 'directory' && (agentForm || agentId)) {
    const agent = agents.find(item => item.id === agentId)
    if (agentId && !agent) return <div className="page"><Panel>
      <a href="#agents/directory">返回角色管理</a>
      <Empty>{catalogAvailable ? '找不到这个角色' : '角色资料暂时无法加载'}</Empty>
    </Panel></div>
    if (agentForm) return <AgentEditor key={agent?.id ?? 'create'} agent={agent} tools={tools} toolsError={toolsError}
      specialties={knownSpecialties} onSaved={onAgentSaved}/>
    if (agent) return <AgentProfile key={agent.id} agent={agent} teams={teams} tools={tools ?? []}/>
  }

  return <div className="page">
    <div className="page-actions catalog-actions">
      {view === 'directory' ? <>
        <div><h2>角色管理</h2><p>配置研发角色与业务专家的职责、工具和交付物。</p></div>
        <Button type="primary" href="#agents/create" icon={<IconPlus/>}>新建角色</Button>
      </> : <>
        <div><h2>团队管理</h2><p>从基础研发团队添加业务专家，组建场景团队。</p></div>
        <Button type="primary" icon={<IconPlus/>} onClick={() => addTeam()}>新建团队</Button>
      </>}
    </div>
    <Panel>
      {view === 'directory' ? <>
          {agents.length ? agentGroups.filter(group => group.items.length).map(group => <section key={group.title} className="catalog-group">
            <h3>{group.title}</h3><div className="directory">{group.items.map(item => <article key={item.id}>
            <div className="directory-heading">
              <div><h3>{item.name}</h3><code>{item.id}{item.version !== undefined ? ` · v${item.version}` : ''}</code></div>
              <Button href={'#agents/directory/' + item.id + '/edit'}>编辑</Button>
            </div>
            {item.instructions && <p className="excerpt">{agentSummary(item)}</p>}
            {!!item.specialties?.length && <div className="chip-row">{item.specialties.map(label => <Tag key={label}>{specialtyName(label)}</Tag>)}</div>}
            <div className="directory-section"><b>可用工具</b><span>{item.tools.map(name => toolLabels[name] ?? tools?.find(tool => tool.name === name)?.description ?? name).join('、') || '无'}</span></div>
            <div className="directory-section"><b>交付物</b><span>{item.outputs?.map(output => outputNames[output] ?? output).join('、') || '—'}</span></div>
            {!!item.work_steps?.length && <details className="agent-handoffs">
              <summary>查看任务交接</summary>
              {item.work_steps.map(step => <div key={step.task_id}>
                <strong>{step.name}</strong>
                <dl>
                  <dt>读取</dt><dd>{step.input_refs.map(ref => outputNames[ref] ?? ({ requirement: '用户需求', previous_diagnostics: '返工时的测试反馈' } as Record<string, string>)[ref] ?? ref).join('、') || '已发布的场景快照'}</dd>
                  <dt>执行方式</dt><dd>{step.execution}</dd>
                  <dt>交付给</dt><dd>{step.next_tasks.join('、') || '任务交付与运行回放'}</dd>
                </dl>
              </div>)}
            </details>}
            {isSpecialist(item) && editableTeams.some(team => !team.agent_ids.includes(item.id)) &&
              <Button type="text" size="small" onClick={() => assign(item, editableTeams.find(team => !team.agent_ids.includes(item.id))!)}>加入团队</Button>}
            <a href={'#agents/directory/' + item.id}>查看角色详情</a>
          </article>)}</div></section>) : <Empty>暂无 Agent</Empty>}
      </> : <>
          {teams.length ? teamGroups.filter(group => group.items.length).map(group => <section key={group.title} className="catalog-group">
            <h3>{group.title}</h3><div className="directory team-list">{group.items.map(team => <article key={team.id}>
            <div className="directory-heading">
              <div><h3>{team.name}</h3><code>{team.id}{team.version !== undefined ? ` · v${team.version}` : ''}</code></div>
              {team.kind === 'base' ? <Button onClick={() => addTeam(team)}>用此模板组队</Button>
                : <Button onClick={() => setEditor({ value: { ...team }, existing: true })}>编辑团队</Button>}
            </div>
            <TeamRoster ids={team.agent_ids} agents={agents}/>
            {team.kind !== 'base' && <div className="directory-section"><b>已发布场景</b><span>
              {scenes.filter(scene => scene.published_team_id === team.id).map(scene => scene.name).join('、') || '尚未绑定'}
            </span></div>}
          </article>)}</div></section>) : <Empty>尚未保存团队</Empty>}
      </>}
    </Panel>
    <Drawer visible={Boolean(editor)} title={editor?.adding ? '将专家加入团队' : (editor?.existing ? '编辑团队' : '新建团队')}
      onCancel={() => !saving && setEditor(undefined)} width="min(100vw, 580px)"
      footer={<div className="drawer-actions">
        <Button disabled={saving} onClick={() => setEditor(undefined)}>取消</Button>
        <Button type="primary" loading={saving} onClick={() => void save()}>保存</Button>
      </div>}>
      {editor?.adding && <Form layout="vertical">
        <Form.Item label="选择团队" extra={`保存后，${editor.adding.name} 将进入该团队的新版本。`}>
          <Select value={editor.value.id} options={editableTeams.filter(team => !team.agent_ids.includes(editor.adding!.id)).map(team => ({ value: team.id, label: team.name }))}
            onChange={id => { const team = editableTeams.find(item => item.id === id); if (team && editor.adding) assign(editor.adding, team) }}/>
        </Form.Item>
        <TeamRoster ids={editor.value.agent_ids} agents={agents}/>
      </Form>}
      {editor && !editor.adding && <Form layout="vertical">
        <Form.Item label="团队编码" required><Input value={editor.value.id} disabled={editor.existing}
          onChange={id => setEditor({ ...editor, value: { ...editor.value, id } })}/></Form.Item>
        <Form.Item label="团队名称" required><Input value={editor.value.name}
          onChange={name => setEditor({ ...editor, value: { ...editor.value, name } })}/></Form.Item>
        {[false, true].map(specialist => {
          const pool = agents.filter(member => isSpecialist(member) === specialist)
          const ids = new Set(pool.map(member => member.id))
          return <Form.Item key={String(specialist)} label={specialist ? '业务专家' : '研发成员'}>
            <Select mode="multiple" placeholder={specialist ? '添加领域、指标和来源核验专家' : '选择研发角色'}
              options={pool.map(member => ({ value: member.id, label: member.name }))}
              value={editor.value.agent_ids.filter(id => ids.has(id))}
              onChange={selected => setEditor({ ...editor, value: { ...editor.value,
                agent_ids: [...editor.value.agent_ids.filter(id => !ids.has(id)), ...selected],
              } })}/>
          </Form.Item>
        })}
        {missing.length > 0 && <p className="team-gap">要运行完整研发流程，还需能交付{missing.join('、')}的成员。</p>}
      </Form>}
    </Drawer>
  </div>
}
