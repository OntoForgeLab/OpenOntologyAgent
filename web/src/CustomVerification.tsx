import { functionHref } from './functionDraft'
import type { validationSummary } from './validationSummary'
import './validationSummary.css'

function valueText(value:unknown) {
  if (typeof value==='boolean') return value ? '是' : '否'
  if (value==null || value==='') return '未填写'
  return typeof value==='object' ? JSON.stringify(value) : String(value)
}

export function ValidationSummary({summary,onEvidence,completed}:{
  summary:ReturnType<typeof validationSummary>
  onEvidence?:(seq:number)=>void
  completed:boolean
}) {
  if (!summary) return null
  const {ref,name,version,base,inputs,quality}=summary
  const caption=<span title={ref.revision}>{name}{version!=null && ' · v'+version} · <code>{ref.revision.slice(0,12)}</code></span>
  return <aside className="custom-verification" aria-label="自定义函数核验摘要">
    <header>
      <strong>自定义核验</strong>
      {onEvidence ? <a href={functionHref(ref)}>{caption}</a> : caption}
      {base && <small title={base.revision}>同时执行内置必检 · {base.code} · {base.revision.slice(0,10)}</small>}
    </header>
    <dl>
      <div><dt>现场参数</dt><dd>{inputs.length ? inputs.map(({label,value},index)=>
        <span key={index}>{label} <b>{valueText(value)}</b></span>) : '未传入额外参数'}</dd></div>
      <div><dt>质量复算</dt><dd>{quality ? <>
        {quality.outputs.length ? quality.outputs.map(({label,value})=><span key={label}>{label} <b>{valueText(value)}</b></span>) : '通过'}
        {onEvidence ? <button type="button" onClick={()=>onEvidence(quality.seq)}>核对记录 #{quality.seq}</button>
          : <small>回放事件 #{quality.seq}</small>}
      </> : completed ? '未找到可核对的复算记录' : '尚无已核实的结果'}</dd></div>
    </dl>
  </aside>
}
