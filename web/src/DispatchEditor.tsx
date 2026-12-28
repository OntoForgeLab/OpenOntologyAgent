import { Button, Checkbox, Input, InputNumber } from '@arco-design/web-react'
import type { DispatchPolicy, Experience, MatchConstraint, OntologyField, OntologyModel } from './api'
import { comparisons, dispatchFields, fieldName, numeric, walkLabels, walkSteps, type Walk } from './dispatchFields'
import './dispatchEditor.css'

type ModelProps = {models:OntologyModel[]}
type RuleOp = MatchConstraint['operator']
const ops = Object.keys(comparisons) as RuleOp[]
const choices = (fields:OntologyField[]) => fields.map(f=><option key={f.name} value={f.name}>{fieldName(f)} · {f.name}</option>)

export function DispatchEditor({policy:p, models, onChange}:ModelProps & {policy:DispatchPolicy; onChange:(value:DispatchPolicy)=>void}) {
  const {jobs,hubs,pairs}=dispatchFields(models)
  const checks=p.checks ?? []
  const update=(d:Partial<DispatchPolicy>)=>onChange({...p,...d})
  const operators=ops.filter(op=>pairs(op).length)
  const groupFields=jobs.filter(f=>f.type==='string')
  function addRule() {
    const combinations=operators.flatMap(operator=>pairs(operator).map(({job,hub})=>({
      name:fieldName(job), operator, demand:job.name, supply:hub.name,
    })))
    const next=combinations.find(c=>!checks.some(r=>r.operator===c.operator && r.demand===c.demand && r.supply===c.supply))
    if(!next)return
    if(checks.some(c=>c.name===next.name))next.name='匹配条件 '+(checks.length+1)
    update({checks:[...checks,next]})
  }
  return <div className="scene-form-config" data-section="dispatch">
    <p>本体函数按以下字段和条件核验每份方案。更新后需发布，再发起任务。历史运行仍使用原版本。</p>
    <div className="config-fields">
      {([['item','分配对象'],['destination','接收节点'],['unit','计量单位']] as const).map(([key,label])=>
        <label key={key}>{label}<Input aria-label={label} value={p[key]} maxLength={key==='unit'?8:20} onChange={v=>update({[key]:v})}/></label>)}
    </div>
    <div className="config-fields">
      {([['demand','需求量'],['capacity','可用容量'],['priority','优先级'],['deadline','抵达时限']] as const).map(([key,label])=>
        <label key={key}>{label}<select aria-label={label} value={p[key]} onChange={e=>update({[key]:e.target.value})}>
          {choices((key==='capacity'?hubs:jobs).filter(numeric))}
        </select></label>)}
      {([['reserve','每处预留量',1000000],['budget','默认预算（元）',100000000]] as const).map(([key,label,max])=>
        <label key={key}>{label}<InputNumber aria-label={label} value={p[key]} min={0} max={max} precision={0}
          onChange={v=>update({[key]:v ?? 0})}/></label>)}
    </div>
    <div className="config-check">
      <Checkbox checked={p.together} disabled={!groupFields.length} onChange={together=>update({together,group:p.group||groupFields[0]?.name})}>同组一起分配</Checkbox>
      {p.together&&<select aria-label="分组字段" value={p.group} onChange={e=>update({group:e.target.value})}>{choices(groupFields)}</select>}
    </div>
    <Checkbox checked={p.fill} onChange={fill=>update({fill})}>已有安排不动时，不得遗漏仍能直接放入的{p.item}</Checkbox>
    <p>所有匹配条件都须满足。左侧取需求字段，右侧取接收节点字段。</p>
    {checks.map((r,i)=>{
      const change=(patch:Partial<MatchConstraint>)=>update({checks:checks.map((a,j)=>i===j?{...a,...patch}:a)})
      const pairsNow=pairs(r.operator)
      return <div className="config-block" key={i}>
        <header>
          <Input value={r.name} aria-label={'条件名称 '+(i+1)} placeholder="不满足时显示的原因" maxLength={42} onChange={name=>change({name})}/>
          <Button type="text" size="small" onClick={()=>update({checks:checks.filter((_,j)=>j!==i)})}>移除此条件</Button>
        </header>
        <div className="config-fields">
          <select aria-label={'需求字段 '+(i+1)} value={r.demand} onChange={e=>{
            const demand=e.target.value
            const candidates=pairsNow.filter(v=>v.job.name===demand)
            change({demand,supply:candidates.find(v=>v.hub.name===r.supply)?.hub.name ?? candidates[0].hub.name})
          }}>{choices(jobs.filter(f=>pairsNow.some(v=>v.job.name===f.name)))}</select>
          <select aria-label={'匹配方式 '+(i+1)} value={r.operator} onChange={e=>{
            const operator=e.target.value as RuleOp
            const all=pairs(operator)
            const next=all.find(v=>v.job.name===r.demand&&v.hub.name===r.supply) ?? all.find(v=>v.job.name===r.demand) ?? all[0]
            change({operator,demand:next.job.name,supply:next.hub.name})
          }}>{operators.map(op=><option key={op} value={op}>{comparisons[op]}</option>)}</select>
          <select aria-label={'接收字段 '+(i+1)} value={r.supply} onChange={e=>change({supply:e.target.value})}>
            {choices(hubs.filter(f=>pairsNow.some(v=>v.hub.name===f.name&&v.job.name===r.demand)))}
          </select>
        </div>
      </div>
    })}
    <Button size="small" onClick={addRule} disabled={checks.length>=12 || !operators.length}>添加匹配条件</Button>
  </div>
}

function WalkEditor({walk,models,onChange}:ModelProps & {walk:Walk;onChange:(w:Walk)=>void}) {
  let from=walk.start
  const steps=walk.path.map((key,i)=>{
    const options=walkSteps(models,from)
    from=options.find(s=>s.key===key)?.to ?? ''
    return <select aria-label={'第 '+(i+1)+' 步关系'} key={i} value={key} onChange={e=>{
      onChange({...walk,path:[...walk.path.slice(0,i),e.target.value]})
    }}>{options.map(s=><option value={s.key} key={s.key}>{s.label}</option>)}</select>
  })
  const next=walkSteps(models,from)
  return <>
    <div className="config-fields">
      <select aria-label="分析起点" value={walk.start} onChange={e=>{
        const start=e.target.value
        onChange({...walk,start,path:[walkSteps(models,start)[0].key]})
      }}>
        {models.flatMap(m=>m.objects).filter(o=>walkSteps(models,o.id).length).map(o=><option key={o.id} value={o.id}>从{o.name}出发</option>)}
      </select>
      {steps}
      {steps.length<6&&!!next.length&&<select aria-label="追加关系" value="" onChange={e=>onChange({...walk,path:[...walk.path,e.target.value]})}>
        <option disabled value="">追加关系…</option>
        {next.map(s=><option key={s.key} value={s.key}>{s.label}</option>)}
      </select>}
    </div>
    {steps.length>1&&<Button type="text" size="small" onClick={()=>onChange({...walk,path:walk.path.slice(0,-1)})}>退回上一步</Button>}
  </>
}

export function ExperienceEditor({value:e,models,onChange}:ModelProps & {value:Experience;onChange:(v:Experience)=>void}) {
  const update=(d:Partial<Experience>)=>onChange({...e,...d})
  const walks=e.walks ?? []
  const start=models.flatMap(m=>m.objects).find(o=>walkSteps(models,o.id).length)?.id
  const addRole=()=>{
    let n=1
    while(e.roles.some(r=>r.id==='role-'+n))n++
    update({roles:[...e.roles,{id:'role-'+n,name:'复核人员 '+n,focus:'核对当前结果及其依据。',questions:['当前结果有哪些限制？']}]})
  }
  return <div className="scene-form-config" data-section="experience">
    <div className="config-fields">
      <label>应用标题<Input aria-label="应用标题" value={e.title} maxLength={48} onChange={title=>update({title})}/></label>
      <label>区域或范围<Input aria-label="区域或范围" value={e.region} maxLength={48} onChange={region=>update({region})}/></label>
      <label>界面配色<select aria-label="界面配色" value={e.theme||'teal'} onChange={v=>update({theme:v.target.value as Experience['theme']})}>
        <option value="teal">青绿</option><option value="amber">琥珀</option><option value="indigo">靛蓝</option>
      </select></label>
    </div>
    <label>数据来源与使用范围<Input.TextArea aria-label="数据来源与使用范围" value={e.caption} maxLength={220} autoSize={{minRows:2,maxRows:5}} onChange={caption=>update({caption})}/></label>
    <h4>问答角色</h4>
    <p>调整回答侧重点及示例问题。每个角色都只读当前应用数据，使用工作台默认模型。角色不参与方案投票。</p>
    {e.roles.map((r,i)=>{
      const change=(patch:Partial<typeof r>)=>update({roles:e.roles.map((item,j)=>i===j?{...item,...patch}:item)})
      return <details className="config-block" key={r.id}>
        <summary>{r.name || '未命名角色'} · {r.questions.length} 个问题</summary>
        <header>
          <Input aria-label="问答角色名称" maxLength={24} value={r.name} onChange={name=>change({name})}/>
          <Button type="text" size="small" disabled={e.roles.length===1} onClick={()=>update({roles:e.roles.filter((_,j)=>j!==i)})}>移除角色</Button>
        </header>
        <label>关注点<Input.TextArea aria-label="角色关注点" maxLength={240} autoSize={{minRows:1,maxRows:6}} value={r.focus} onChange={focus=>change({focus})}/></label>
        {r.questions.map((q,j)=><header key={j}>
          <Input aria-label={'示例问题 '+(j+1)} placeholder="填写提问示例" maxLength={120} value={q} onChange={v=>change({questions:r.questions.map((a,k)=>k===j?v:a)})}/>
          <Button size="small" type="text" disabled={r.questions.length===1} onClick={()=>change({questions:r.questions.filter((_,k)=>k!==j)})}>移除问题</Button>
        </header>)}
        <Button size="small" disabled={r.questions.length>=5} onClick={()=>change({questions:[...r.questions,'']})}>添加示例问题</Button>
      </details>
    })}
    <Button size="small" disabled={e.roles.length>=6} onClick={addRole}>添加问答角色</Button>
    {start&&<><h4>专题分析路径</h4>
      <p>从一种对象出发，按本体关系逐步查找。切换某一步会重置其后路径。架构 Agent 从可用数据中选择图表维度与指标。</p>
      {walks.map((walk,i)=>{
        const replace=(w:Walk)=>update({walks:walks.map((a,j)=>i===j?w:a)})
        return <details key={i} className="config-block">
          <summary>{walk.name || '未命名路径'} · {walk.path.length} 步</summary>
          <header>
            <Input value={walk.name} aria-label="分析名称" maxLength={48} onChange={name=>replace({...walk,name})}/>
            <Button size="small" type="text" onClick={()=>update({walks:walks.filter((_,j)=>i!==j)})}>移除路径</Button>
          </header>
          <WalkEditor models={models} walk={walk} onChange={replace}/>
        </details>
      })}
      <Button size="small" disabled={walks.length>=8} onClick={()=>update({walks:[...walks,{name:'分析路径 '+(walks.length+1),start,path:[walkSteps(models,start)[0].key]}]})}>添加分析路径</Button>
    </>}
  </div>
}

export function PolicySummary({models,policy:p}:ModelProps & {policy:DispatchPolicy}) {
  const {jobs,hubs}=dispatchFields(models)
  const field=(name:string,fields=jobs)=>{
    const f=fields.find(f=>f.name===name)
    return f?fieldName(f):name
  }
  return <section>
    <h4>分配约束 · 函数强制执行</h4>
    <p>{p.together?'按'+field(p.group!)+'合并，同组一起分配':'逐项分配'}。每个{p.destination}从{field(p.capacity,hubs)}中预留 {p.reserve} {p.unit}，默认预算 ¥{p.budget.toLocaleString('zh-CN')}。</p>
    <p>需求取{field(p.demand)}，排序参考{field(p.priority)}，抵达不得晚于{field(p.deadline)}。{p.fill?'禁止遗漏仍能直接放入的'+p.item+'。':'允许保留闲置容量。'}</p>
    <ul>{p.checks?.map(c=><li key={c.name}>{c.name} · {field(c.demand)} {comparisons[c.operator]} {field(c.supply,hubs)}</li>)}</ul>
  </section>
}

export function ExperienceSummary({models,value:e}:ModelProps & {value:Experience}) {
  return <section>
    <h4>交付应用与问答</h4>
    <p>{e.title} · {e.region}</p><small>{e.caption}</small>
    {e.roles.map(r=><details className="role-explanation" key={r.id}>
      <summary>{r.name} · {r.questions.length} 个示例问题</summary><p>{r.focus}</p>
      <ul>{r.questions.map((q,i)=><li key={i}>{q}</li>)}</ul>
    </details>)}
    {e.walks?.map(w=><p key={w.name}>{w.name} · {walkLabels(models,w).join(' / ')}</p>)}
  </section>
}
