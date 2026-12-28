import { Tag } from '@arco-design/web-react'
import type { Agent } from './api'
import './team.css'

export const outputNames: Record<string, string> = {
  RequirementSpec: '产品需求', SourceEvidence: '来源证据', DomainContract: '对象与关系',
  MetricContract: '指标与明细', ArchitectureSpec: '架构设计', PageShell: '页面骨架',
  CodeChange: '应用源码', TestReport: '测试报告',
}

const presetResponsibilities: Record<string, string> = {
  architect: '设计业务视图、筛选条件和证据下钻路径，明确验收条件。',
  frontend: '设计页面骨架与视觉系统，用 CSS 实现布局，脚本由平台内嵌，保证断网可用。',
  developer: '在既定外壳内实现业务视图和查询交互，交付可运行的应用源码。',
  tester: '核对指标与来源明细，验证筛选、下钻和应用构建。',
}

export function agentSummary(agent: Agent) {
  return agent.preset && agent.version === 1
    ? presetResponsibilities[agent.id] ?? agent.instructions
    : agent.instructions
}

export const expertProfiles = {
  DomainContract: { name: '领域专家', instructions: '沿本体关系核对业务对象，记录明细和原文出处。',
    tools: ['ontology_get_snapshot', 'ontology_query_objects', 'ontology_get_related'] },
  MetricContract: { name: '指标专家', instructions: '按已发布的指标口径验算结果，保留支持该数值的对象明细。',
    tools: ['ontology_query_metrics'] },
  SourceEvidence: { name: '来源核验专家', instructions: '核对公开资料的发布机构、日期和原文位置。', tools: ['docs_search'] },
}

const specialtyNames: Record<string, string> = {
  'supply-impact': '产业与供应链', 'shelter-allocation': '应急资源与安置', 'service-recovery': '公共服务恢复',
}

export const specialtyName = (key: string) => specialtyNames[key] ?? key
export const isSpecialist = (agent: Agent) =>
  agent.role_group ? agent.role_group === 'specialist' : agent.outputs?.some(output => Object.hasOwn(expertProfiles, output)) ?? false

export const optionalOutputs = new Set(['PageShell'])

export function blockingCapabilities(missing?: string[]) {
  return (missing ?? []).filter(output => !optionalOutputs.has(output))
}

const baselineOrder = ['product', 'architect', 'frontend', 'developer', 'tester']

/** Mirrors backend Registry._baseline for embedded scene teams that predate newly added engineering roles. */
export function withBaselineRoles(ids: string[], agents: Agent[]) {
  const known = new Set(agents.map(agent => agent.id))
  const order = [...ids]
  for (let position = 0; position < baselineOrder.length; position++) {
    const role = baselineOrder[position]
    if (!known.has(role) || order.includes(role)) continue
    let anchor: string | undefined
    for (let i = position - 1; i >= 0; i--) {
      if (order.includes(baselineOrder[i])) {
        anchor = baselineOrder[i]
        break
      }
    }
    order.splice(anchor === undefined ? 0 : order.indexOf(anchor) + 1, 0, role)
  }
  return order
}

export function missingOutputs(ids: string[], agents: Agent[]) {
  const available = new Set(agents.filter(member => ids.includes(member.id)).flatMap(member => member.capabilities ?? member.outputs ?? []))
  return Object.keys(outputNames)
    .filter(output => !optionalOutputs.has(output) && !available.has(output))
    .map(output => outputNames[output])
}

export function TeamRoster({ ids, agents, detailed }: { ids: string[]; agents: Agent[]; detailed?: boolean }) {
  const members: Agent[] = ids.map(id => agents.find(agent => agent.id === id) ?? { id, name: id, tools: [] })
  return <div className="team-roster">
    {[false, true].map(specialist => {
      const group = members.filter(member => isSpecialist(member) === specialist)
      return group.length > 0 && <div key={String(specialist)} className={specialist ? 'specialists' : 'engineers'}><b>{specialist ? '业务专家' : '研发成员'}</b>
        <span className="chip-row">{group.map(member => <Tag key={member.id}>{member.name}{member.version ? ' · v' + member.version : ''}</Tag>)}</span>
      </div>
    })}
    {detailed && <details className="roster-detail"><summary>查看成员、授权工具和指令</summary>
      {members.map(member => <details key={member.id}><summary>{member.name} · {member.id} · {member.version ? 'v'+member.version : '未记录版本'}</summary>
        <p>{member.instructions ?? '未记录指令'}</p><p>工具 · {member.tools?.join('、') || '无'}</p>
        {Object.entries(member.prompt_templates ?? {}).map(([name, value]) => <details key={name}><summary>{name}</summary><pre>{value}</pre></details>)}
      </details>)}
    </details>}
  </div>
}
