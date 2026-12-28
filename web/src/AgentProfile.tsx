import { useEffect, useState } from 'react'
import { Button, Spin, Tag } from '@arco-design/web-react'
import { IconArrowLeft, IconEdit, IconRobot, IconUserGroup } from '@arco-design/web-react/icon'
import { api, errorText, type Agent, type AgentCard, type Team, type Tool } from './api'
import { ErrorBanner, Panel } from './components'
import { agentSummary, isSpecialist, outputNames, specialtyName } from './teamConfig'
import './AgentProfile.css'

const inputNames: Record<string, string> = {
  ...outputNames, requirement: '用户需求', previous_diagnostics: '返工时的测试反馈',
}

function ProtocolCard({ id }: { id: string }) {
  const [card, setCard] = useState<AgentCard>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    api.agentCard(id, controller.signal)
      .then(value => { if (!controller.signal.aborted) setCard(value) })
      .catch(reason => { if (!controller.signal.aborted) setError(errorText(reason)) })
    return () => controller.abort()
  }, [id, attempt])
  if (error) return <ErrorBanner action={<Button size="mini" onClick={() => setAttempt(attempt + 1)}>重试</Button>}>{error}</ErrorBanner>
  if (!card) return <div role="status"><Spin size={16}/> 正在读取协议资料</div>
  return <>
    <dl className="agent-profile-facts">
      <dt>协议版本</dt><dd>A2A {card.protocolVersion}</dd>
      <dt>传输方式</dt><dd>{card.preferredTransport}</dd>
      <dt>服务地址</dt><dd><code>{card.url}</code></dd>
      <dt>输入格式</dt><dd>{card.defaultInputModes.join('、')}</dd>
      <dt>输出格式</dt><dd>{card.defaultOutputModes.join('、')}</dd>
    </dl>
    {!!card.skills.length && <div className="agent-protocol-skills"><h4>对外声明的能力</h4>
      <ul>{card.skills.map(skill => <li key={skill.id}><b>{skill.name}</b><span>{skill.description}</span></li>)}</ul>
    </div>}
  </>
}

export function AgentProfile({ agent, teams, tools }: { agent: Agent; teams: Team[]; tools: Tool[] }) {
  const [protocolOpen, setProtocolOpen] = useState(false)
  const membersOf = teams.filter(team => team.agent_ids.includes(agent.id))
  const specialist = isSpecialist(agent)
  const roleLabel = specialist ? '业务专家' : '研发角色'
  const summary = agentSummary(agent)
  const steps = agent.work_steps ?? []
  const toolsByName = new Map(tools.map(tool => [tool.name, tool.description]))
  return <div className="page agent-profile">
    <a className="agent-profile-back" href="#agents/directory"><IconArrowLeft/> 返回角色管理</a>
    <header className="agent-profile-header">
      <span className="agent-profile-icon" aria-hidden="true"><IconRobot/></span>
      <div className="agent-profile-title">
        <div><h2>{agent.name}</h2><Tag>{agent.preset ? '内置' : '自建'}{roleLabel}</Tag></div>
        <p><code>{agent.id}</code>{agent.version !== undefined && <span>版本 {agent.version}</span>}</p>
      </div>
      <Button type="primary" href={`#agents/directory/${encodeURIComponent(agent.id)}/edit`} icon={<IconEdit/>}>编辑角色</Button>
    </header>
    <div className="agent-profile-columns">
      <div>
        <Panel title="角色职责">
          {summary && summary !== agent.instructions && <p className="agent-profile-summary">{summary}</p>}
          <h4>执行指令</h4><p className="agent-profile-instructions">{agent.instructions || '暂无执行指令'}</p>
          {!!agent.specialties?.length && <div className="agent-profile-tags"><span>专长</span>{agent.specialties.map(value => <Tag key={value}>{specialtyName(value)}</Tag>)}</div>}
        </Panel>
        <Panel title="任务交接">
          {steps.length ? steps.map(step => <section key={step.task_id} className="agent-work-step">
            <h4>{step.name}</h4>
            <dl className="agent-profile-facts">
              <dt>读取</dt><dd>{step.input_refs.map(ref => inputNames[ref] ?? ref).join('、') || '已发布的场景快照'}</dd>
              <dt>执行方式</dt><dd>{step.execution}</dd>
              <dt>交付物</dt><dd>{outputNames[step.output] ?? step.output}</dd>
              <dt>下游任务</dt><dd>{step.next_tasks.join('、') || '任务交付与运行回放'}</dd>
            </dl>
          </section>) : <>
            <p className="muted">当前配置没有可执行的交接任务。</p>
            {!!agent.outputs?.length && <div className="agent-profile-tags"><span>已配置交付物</span>{agent.outputs.map(output =>
              <Tag key={output}>{outputNames[output] ?? output}</Tag>)}</div>}
          </>}
        </Panel>
      </div>
      <div>
        <Panel title="可用工具">
          {agent.tools.length ? <ul className="agent-profile-list">{agent.tools.map(name => <li key={name}>
            <strong>{toolsByName.get(name) || name}</strong>
            {toolsByName.get(name) && <code>{name}</code>}
          </li>)}</ul> : <p className="muted">该角色未配置工具。</p>}
        </Panel>
        <Panel title="所属团队">
          {membersOf.length ? <ul className="agent-profile-teams">{membersOf.map(team =>
            <li key={team.id}><IconUserGroup aria-hidden="true"/><span>{team.name}</span></li>)}</ul>
            : <p className="muted">该角色尚未加入团队。</p>}
        </Panel>
      </div>
    </div>
    <details className="agent-protocol-panel" open={protocolOpen} onToggle={e => setProtocolOpen(e.currentTarget.open)}>
      <summary>A2A 协议详情</summary>
      {protocolOpen && <div><ProtocolCard key={agent.id} id={agent.id}/></div>}
    </details>
  </div>
}
