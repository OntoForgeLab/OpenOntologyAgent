import {IconCheckCircle, IconCode, IconApps, IconBranch} from '@arco-design/web-react/icon'
import {useEffect, useRef, useState} from 'react'
import {EventCard} from './components'
import type {ReplayData} from './api'
import type {Evidence, Release} from './ReleaseCases'
import './deliveryProof.css'

const labels:Record<string,string>={
  'resource-dispatch':'调度方案', 'independent-allocation':'分配复算', 'map-nodes':'地图点位',
  'arrival-chart':'到达时限', 'compare-map':'提案上图', 'disruption-restore':'停用与还原',
  'budget-restore':'预算与还原', 'route-interruption':'线路中断', 'proposal-comparison':'提案对照',
  'designer-charts':'专题图表', 'record-membership':'记录范围', 'record-details':'筛选与明细',
  'supply-impact':'经营路径与企业去重',
}

type Props={proof:NonNullable<Evidence['proof']>; replay:ReplayData; entry:Release; method:string}

export function DeliveryProof({proof,replay,entry,method}:Props) {
  const [selected,setSelected]=useState<number>()
  const panel=useRef<HTMLDivElement>(null)
  const trigger=useRef<HTMLButtonElement|null>(null)
  useEffect(()=>{
    if(selected && panel.current) {
      panel.current.focus({preventScroll:true})
      panel.current.scrollIntoView({block:'nearest'})
    }
  },[selected])
  function dismiss() {
    setSelected(undefined)
    trigger.current?.focus()
  }
  function link(text:string,seq:number) {
    return <button type="button" className="proof-link" aria-expanded={selected===seq}
      onClick={e=>{
        trigger.current=e.currentTarget
        setSelected(selected===seq?undefined:seq)
      }}>{text} #{seq}</button>
  }
  const latest=(id:string)=>replay.artifacts?.filter(a=>a.artifact_id===id).sort((a,b)=>b.version-a.version)[0]?.content
  const source=latest('implementation')?.source_files as Record<string,string>|undefined
  const code=source?.['src/app.js']
  const result=latest('TestReport')
  const views=Array.isArray(result?.app_views)?result.app_views.filter((v):v is string=>typeof v==='string'):[]
  const checks=Array.isArray(result?.domain_checks)?result.domain_checks.filter((v):v is string=>typeof v==='string'):[]
  const record=result?.record_browser as {ids?:string[];filtered_ids?:string[]}|undefined
  const run=replay.run
  const model=run?.model_profile
  const tally=(kind:string)=>replay.events.filter(e=>e.type===kind).length
  const sent=replay.events.filter(e=>e.type==='a2a_message'&&e.payload.direction==='request').length
  const repairs=tally('automatic_repair')
  const resolution=latest('design')?.decision as {rationale?:string}|undefined
  const outcome=entry.preview?.story || entry.outcome || ''
  const verification=replay.events.filter(e=>e.type==='delivery_verified').at(-1)
  const event=replay.events.find(e=>e.seq===selected)
  const developer=replay.events.find(e=>e.seq===proof.response)
  const request=replay.events.find(e=>e.type==='model_request' && e.payload.request_id &&
    e.payload.request_id===developer?.payload.request_id)
  const design=replay.events.filter(e=>e.type==='artifact_created' && e.payload.artifact_id==='design').at(-1)
  const agents=new Map(run?.team_snapshot?.agents?.map(a=>[a.id,a.name]))
  return <div className="delivery-proof">
    <div className="proof-result">
      <div>
        <span><IconCheckCircle/> 已通过交付验收</span><b>{method}</b>
        <p>{outcome || run?.requirement}</p>
        {resolution?.rationale&&<details><summary>查看决定依据</summary><p>{resolution.rationale}</p></details>}
      </div>
      <dl>
        <div><dt>模型请求</dt><dd>{tally('model_request')}</dd></div>
        <div><dt>A2A 派发</dt><dd>{sent}</dd></div>
        <div><dt>MCP 调用</dt><dd>{tally('mcp_call')}</dd></div>
        <div><dt>自动返工</dt><dd>{repairs}</dd></div>
      </dl>
    </div>
    <div className="proof-heading">
      <strong>这份应用由谁完成</strong>
      {model&&<small>运行时模型配置　{model.name} · v{model.version}　接口模型名　{model.model_name}</small>}
    </div>
    <ol className="proof-parts">
      <li>
        <h4><IconBranch/> 平台与本体</h4>
        <p>场景提供数据与规则，平台提供业务视图、试算和查询组件。</p>
        <small>场景版本　{entry.revision.slice(0,12)}</small>
        {verification&&<div>{link('最终复算',verification.seq)}</div>}
      </li>
      <li>
        <h4><IconApps/> 架构 Agent</h4>
        {proof.charts.length>0?<><p>选定分组、度量、图形和排序。平台按快照汇总绘图。</p>
          <ul>{proof.charts.map((title,i)=><li key={i}>{title}</li>)}</ul></>:
          <p>本次运行没有单独选定专题图表。</p>}
        {design&&<div>{link('架构存档',design.seq)}</div>}
      </li>
      <li>
        <h4><IconCode/> 开发 Agent</h4>
        <p>{latest('implementation')?.implementation === 'platform record browser'
          ? '采用平台标准记录组件，模型参与选择展示字段和顺序。本次交付仅包含内置视图，未包含自定义页签。'
          : '编写原始记录的展示、筛选与明细交互。已核对实际页面内嵌的脚本。'}</p>
        {views.length>0&&<p>已检查新增页签的显示和切换　{views.join('、')}</p>}
        <div>{request&&link('请求',request.seq)}{link('响应',proof.response)}{link('写入',proof.patch)}</div>
      </li>
    </ol>
    {event&&<div className="proof-event" ref={panel} tabIndex={-1} role="region" aria-label="本次运行的原始事件"
      onKeyDown={e=>{if(e.key==='Escape'){e.stopPropagation();dismiss()}}}>
      <div className="proof-heading"><strong>原始事件</strong>
        <button type="button" className="proof-link" onClick={dismiss}>收起记录</button></div>
      <div className="run-timeline"><EventCard key={event.seq} event={event} agents={agents} initiallyOpen/></div>
    </div>}
    {code&&<details className="proof-module">
      <summary>查看开发产物　src/app.js <span>{proof.bytes.toLocaleString('zh-CN')} 字节</span></summary>
      <div>SHA-256　{proof.hash}</div>
      <pre tabIndex={0} aria-label="开发 Agent 提交的源代码"><code>{code}</code></pre>
    </details>}
    <div className="proof-heading">
      <strong>浏览器验收 · {checks.length} 项</strong>
      <small>{String(result?.browser??'')}　运行编号　{entry.runId}</small>
    </div>
    {record?.ids&&record.filtered_ids&&<p className="proof-count">
      原始记录共 {record.ids.length} 条，本次筛选命中 {record.filtered_ids.length} 条。已核对记录范围、筛选还原和明细。
    </p>}
    <ul className="proof-checks">{checks.map(key=><li key={key} title={key}>
      <IconCheckCircle/>{Object.hasOwn(labels,key)?labels[key]:key}
    </li>)}</ul>
  </div>
}
