import { useEffect, useState } from 'react'
import { Button, Form, Input, InputNumber, Select } from '@arco-design/web-react'
import { api, errorText, type SceneSnapshot, type SceneWorkspace } from './api'
import { ErrorBanner } from './components'

type Case = SceneWorkspace['cases'][number]

function parseWorkspace(text:string) {
  try {
    const view:SceneWorkspace = JSON.parse(text)
    const strings = (v:unknown):v is string[] => Array.isArray(v) && v.every(key => typeof key === 'string')
    return typeof view.title === 'string' && typeof view.object_type === 'string' && strings(view.columns)
      && strings(view.filters ?? []) && strings(view.totals ?? []) && Array.isArray(view.cases)
      && view.cases.every(c => c && typeof c.name === 'string' && strings(c.expected_ids)) ? view : undefined
  } catch { return undefined }
}

export function WorkspaceEditor({dataset, text, onChange}: {
  dataset:string; text:string; onChange:(value:string)=>void
}) {
  const [snapshot,setSnapshot] = useState<SceneSnapshot>()
  const [error,setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    api.dataset(dataset,controller.signal).then(data => {
      if (!controller.signal.aborted) setSnapshot(data)
    }).catch(err => { if (!controller.signal.aborted) setError(errorText(err)) })
    return () => controller.abort()
  },[dataset])
  const value = parseWorkspace(text)
  const types = snapshot?.models.flatMap(m => m.objects) ?? []
  const fields = types.find(o => o.id === value?.object_type)?.fields ?? []
  const options = fields.map(f => ({label:f.label || f.name,value:f.name,type:f.type}))
  const numeric = options.filter(f => f.type === 'number')
  const records = snapshot?.objects.filter(o => o.type === value?.object_type) ?? []
  const patch = (change:Partial<SceneWorkspace>) => onChange(JSON.stringify({...value,...change},null,2))
  const patchCase = (i:number, change:Partial<Case>) => patch({cases:value?.cases.map((c,n) => n === i ? {...c,...change} : c)})
  const label = (key:string) => options.find(f => f.value === key)?.label || key
  return <details className="workspace-edit">
    <summary>应用交互与验收 · {value?.title ?? '检查配置'}</summary>
    <p>验收结果独立填写。更换对象、字段后，请同步核对筛选条件和预期结果。</p>
    {error && <ErrorBanner>{error}</ErrorBanner>}
    {value && snapshot && <Form layout="vertical">
      <Form.Item label="应用标题"><Input value={value.title} onChange={title => patch({title})}/></Form.Item>
      <Form.Item label="展示对象"><Select value={value.object_type} options={types.map(o => ({value:o.id,label:o.name}))}
        onChange={object_type => patch({object_type})}/></Form.Item>
      <Form.Item label="展示字段"><Select mode="multiple" value={value.columns} options={options} onChange={columns => patch({columns})}/></Form.Item>
      <Form.Item label="筛选字段"><Select mode="multiple" value={value.filters ?? []}
        options={options.filter(f => ['date','string'].includes(f.type))} onChange={filters => patch({filters})}/></Form.Item>
      <Form.Item label="分组字段"><Select allowClear value={value.group_by} options={options.filter(f => value.filters?.includes(f.value))}
        onChange={group_by => patch({group_by})}/></Form.Item>
      <Form.Item label="最低值字段"><Select allowClear value={value.minimum_field} options={numeric} onChange={minimum_field => patch({minimum_field})}/></Form.Item>
      <Form.Item label="降序字段"><Select allowClear value={value.sort_desc} options={numeric} onChange={sort_desc => patch({sort_desc})}/></Form.Item>
      <Form.Item label="合计字段"><Select mode="multiple" value={value.totals ?? []} options={numeric} onChange={totals => patch({totals})}/></Form.Item>
      {value.cases.map((item,i) => <details key={i}>
        <summary>{i+1}. {item.name || '未命名用例'} · 预期 {item.expected_ids.length} 条</summary>
        <Form.Item label="用例名称"><Input value={item.name} onChange={name => patchCase(i,{name})}/></Form.Item>
        {value.filters?.map(key => <Form.Item key={key} label={label(key)}>
          <Select allowClear placeholder="不限" value={item.filters?.[key]} options={[...new Set(records.map(o=>String(o.properties[key])))].map(v=>({label:v,value:v}))}
            onChange={v => patchCase(i,{filters:{...item.filters,[key]:v}})}/>
        </Form.Item>)}
        {value.minimum_field && <Form.Item label={label(value.minimum_field)+'最低值'}>
          <InputNumber value={item.minimum} onChange={minimum=>patchCase(i,{minimum})}/></Form.Item>}
        <Form.Item label="搜索词"><Input value={item.query ?? ''} onChange={query => patchCase(i,{query})}/></Form.Item>
        <Form.Item label="预期对象（按显示顺序）"><Select mode="multiple" value={item.expected_ids}
          options={records.map(o=>({label:o.name+' · '+o.id,value:o.id}))} onChange={expected_ids => patchCase(i,{expected_ids})}/></Form.Item>
        {value.totals?.map(key => <Form.Item key={key} label={label(key)+'预期合计'}>
          <InputNumber value={item.expected_totals?.[key]} onChange={n=>patchCase(i,{expected_totals:{...item.expected_totals,[key]:n}})}/>
        </Form.Item>)}
        <Button disabled={value.cases.length <= 1} onClick={() => patch({cases:value.cases.filter((_,n)=>n!==i)})}>移除此用例</Button>
      </details>)}
      <Button disabled={value.cases.length>=16} onClick={() => patch({cases:[...value.cases,{name:'',expected_ids:[]}]})}>添加验收用例</Button>
    </Form>}
    {!value && <ErrorBanner>交互配置格式不完整，请在下方 JSON 中修正。原输入已保留。</ErrorBanner>}
    <details open={!value}><summary>高级设置 · 编辑 JSON</summary>
      <Input.TextArea aria-label="应用交互与验收配置" value={text} onChange={onChange} rows={18}/>
    </details>
  </details>
}
