export type Reference = { source:'release'|'run'; scene:string; id:string }
export type Role = {id:string; name:string; focus:string; questions:string[]}
export type ApplicationContext = {
  title:string
  roles:Role[]
  object_names?:Record<string,string>
  chart_labels?:Record<string,string[]>
  model?:{model_name:string;version:number}
  html_sha256:string
  scene_revision:string
}
export type Answer = {
  reply:string
  interpretation_unavailable?:boolean
  role:string
  evidence:{id:string;title:string;detail:string}[]
  table?:{title:string;summary:string;rows:{label:string;value:string;note:string}[]}
  scope:string
  model_name:string
  model_version:number
}
export type RecordedPrompt = {roleId:string;question:string;results:string[];answer?:Answer}
export type Layer = {
  selected?:string;subject?:string;branch?:string
  comparison?:true
  chart?:{axis:string;row:number}
  assumptions?:{price_change:number;cost_share:number}
  simulation?:{assignments:Record<string,string>;closed_hubs:string[];closed_lanes:string[];budget:number;delay_minutes:number}
}

export function appReference(hash:string):Reference|undefined {
  const match=/^#applications\/(release|run)\/([A-Za-z0-9_-]{1,96})\/([A-Za-z0-9_-]{1,96})$/.exec(hash)
  return match ? {source:match[1] as Reference['source'],scene:match[2],id:match[3]} : undefined
}

export function applicationLink(source:Reference['source'],scene:string,run:string) {
  return '#applications/'+source+'/'+encodeURIComponent(scene)+'/'+encodeURIComponent(run)
}

function record(obj:unknown):obj is Record<string,unknown> {
  return typeof obj==='object' && obj!==null && !Array.isArray(obj)
}
const code=(v:unknown):v is string=>typeof v==='string' && /^[a-zA-Z][a-zA-Z0-9_-]{0,95}$/.test(v)
const integer=(v:unknown,max:number):v is number=>typeof v==='number' && Number.isInteger(v) && v>=0 && v<=max
const list=(v:unknown,max:number):v is string[]=>Array.isArray(v) && v.length<=max && v.every(code)

// This is an untrusted, opaque frame. Accept identifiers and bounded numeric
// controls only. No free text, prompt, model, API action or navigation command.
export function readLayer(message:unknown,revision:string):Layer|undefined {
  if (!record(message)||message.type!=='workbench-view-v1'||!revision||message.revision!==revision||!record(message.view)) return
  const view=message.view
  const layer:Layer={}
  if(view.comparison!==undefined || view.chart!==undefined) {
    if(Object.keys(view).length!==1)return
    if(view.comparison===true)return {comparison:true}
    const c=view.chart
    if(!record(c)||!code(c.axis)||!/^G[1-9][0-9]{0,2}$/.test(c.axis)||!integer(c.row,59))return
    return {chart:{axis:c.axis,row:c.row}}
  }
  for(const key of ['selected','subject','branch'] as const) {
    const value=view[key]
    if(value===undefined||value==='') continue
    if(!code(value))return
    layer[key]=value
  }
  if(view.assumptions!==undefined) {
    const a=view.assumptions
    if(!record(a)||!integer(a.price_change,50)||!integer(a.cost_share,100))return
    layer.assumptions={price_change:a.price_change,cost_share:a.cost_share}
  }
  if(view.simulation!==undefined) {
    const s=view.simulation
    if(layer.assumptions||layer.subject||layer.branch||!record(s)||!record(s.assignments)||!list(s.closed_hubs,30)||!list(s.closed_lanes,1200)||
      !integer(s.budget,100000000)||!integer(s.delay_minutes,1440))return
    const pairs=Object.entries(s.assignments)
    if(pairs.length>200 || !pairs.every(([k,v])=>code(k)&&code(v)))return
    layer.simulation={assignments:Object.fromEntries(pairs) as Record<string,string>, closed_hubs:[...s.closed_hubs],
      closed_lanes:[...s.closed_lanes],budget:s.budget,delay_minutes:s.delay_minutes}
  }
  return layer
}

export function layerName(view:Layer, labels:Pick<ApplicationContext,'object_names'|'chart_labels'>={}) {
  if(view.comparison)return '方案对照 · 提案与裁决'
  if(view.chart){
    const group=labels.chart_labels?.[view.chart.axis]?.[view.chart.row]
    return '专题分析 · '+(group||'当前分组')
  }
  const display=(key:string)=>{
    const name=labels.object_names&&Object.hasOwn(labels.object_names,key)?labels.object_names[key]:key
    return name.length>28?name.slice(0,27)+'…':name
  }
  const selected=view.selected?' · '+display(view.selected):''
  const s=view.simulation
  if(s) {
    const describe=(keys:string[])=>keys.length===1?'（'+display(keys[0])+'）':''
    const stops='停用 '+s.closed_hubs.length+' 处'+describe(s.closed_hubs)
    const lanes=s.closed_lanes.length?'，中断 '+s.closed_lanes.length+' 条线路'+describe(s.closed_lanes):''
    const highlight=[s.closed_hubs,s.closed_lanes].some(keys=>keys.length===1&&keys[0]===view.selected)?'':selected
    return '试算 · '+stops+lanes+'，延误 '+s.delay_minutes+' 分钟，预算 ¥'+s.budget.toLocaleString('zh-CN')+highlight
  }
  if(view.assumptions)return '探索 · 涨幅 '+view.assumptions.price_change+'%，原料占比 '+view.assumptions.cost_share+'%'+selected
  return '交付快照'+selected
}
