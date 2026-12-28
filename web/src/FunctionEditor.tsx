import { useEffect, useRef, useState } from 'react'
import { Button, Checkbox, Form, Input, Message, Modal, Select, Spin } from '@arco-design/web-react'
import { IconArrowLeft, IconPlus } from '@arco-design/web-react/icon'
import {
  api, errorText, type FunctionDependencies, type FunctionField, type OntologyFunction,
  type Run, type Scene, type SceneSnapshot,
} from './api'
import { Empty, ErrorBanner, Panel } from './components'
import { baseFunction, formError, functionForm, starterCode, type FunctionForm } from './functionDraft'
import { FunctionTrialPanel } from './FunctionTrialPanel'

const fieldTypes = [
  {value:'string',label:'文本'}, {value:'integer',label:'整数'}, {value:'number',label:'数值'},
  {value:'boolean',label:'是非'}, {value:'object',label:'单个对象'}, {value:'object_list',label:'多个对象'},
]
function ParameterEditor({fields,base,snapshot,onChange}:{
  fields:FunctionField[];base?:OntologyFunction;snapshot:SceneSnapshot;onChange:(fields:FunctionField[])=>void
}) {
  const types = snapshot.models.flatMap(m=>m.objects)
  const inherited = base?.input_fields?.filter(field=>!field.hidden)
  return <div className="fn-parameters">
    <div className="fn-caption"><h4>现场参数</h4>
      <Button size="small" icon={<IconPlus/>} onClick={()=>onChange([...fields,{code:'',label:'',type:'integer'}])}>添加参数</Button>
    </div>
    {!!inherited?.length && <p>继承参数 · {inherited.map(f=>f.label+'（'+f.code+'）').join('、')}</p>}
    {!fields.length && <p className="fn-hint">添加后，可在场景调试和发起任务时填写。</p>}
    {fields.map((field,index)=>{
      const update = (patch:Partial<FunctionField>) => onChange(fields.map((item,i)=>i===index ? {...item,...patch} : item))
      return <div key={index} className="fn-param">
        <Input aria-label={'参数名称 '+(index+1)} placeholder="参数名称" value={field.label} onChange={label=>update({label})}/>
        <Input aria-label={'参数编码 '+(index+1)} placeholder="参数编码" value={field.code} onChange={code=>update({code})}/>
        <Select aria-label={'参数类型 '+(index+1)} options={fieldTypes} value={field.type} onChange={type=>update({type,object_type:undefined})}/>
        {['object','object_list'].includes(field.type) && <Select aria-label={'参数对象 '+(index+1)} value={field.object_type}
          options={types.map(o=>({value:o.id,label:o.name}))} onChange={object_type=>update({object_type})} placeholder="对象类型"/>}
        <Checkbox checked={!!field.required} onChange={required=>update({required})}>必填</Checkbox>
        <Button size="mini" type="text" status="danger" aria-label={'移除参数 '+(index+1)}
          onClick={()=>onChange(fields.filter((_,i)=>i!==index))}>移除</Button>
      </div>
    })}
  </div>
}

function DependencyEditor({value,snapshot,onChange}:{
  value:FunctionDependencies;snapshot:SceneSnapshot;onChange:(value:FunctionDependencies)=>void
}) {
  const objects = snapshot.models.flatMap(m=>m.objects)
  const links = snapshot.models.flatMap(m=>m.links ?? [])
  const selected = Object.keys(value.objects ?? {})
  return <div className="fn-dependencies">
    <h4>模型依赖</h4>
    <p className="fn-hint">声明源码会用到的对象、字段和关系，便于场景变更后核对。</p>
    <Form.Item label="对象类型">
      <Select aria-label="依赖对象类型" mode="multiple" placeholder="选择对象" value={selected}
        options={objects.map(o=>({value:o.id,label:o.name+' · '+o.id}))}
        onChange={ids=>onChange({...value,objects:Object.fromEntries(ids.map((id:string)=>[id,value.objects?.[id]??[]]))})}/>
    </Form.Item>
    {selected.map(id=>{
      const type=objects.find(o=>o.id===id)
      return <Form.Item key={id} label={(type?.name ?? id)+'字段'}>
        <Select mode="multiple" aria-label={id+' 依赖字段'} value={value.objects?.[id] ?? []} placeholder="选择字段"
          options={type?.fields?.map(f=>({value:f.name,label:(f.label ?? f.name)+' · '+f.name})) ?? []}
          onChange={fields=>onChange({...value,objects:{...value.objects,[id]:fields}})}/>
      </Form.Item>
    })}
    <Form.Item label="关系类型">
      <Select aria-label="依赖关系类型" mode="multiple" placeholder="选择关系" value={Object.keys(value.links ?? {})}
        options={links.map(l=>({value:l.id,label:l.name+' · '+l.source+' → '+l.target}))}
        onChange={(ids:string[])=>onChange({...value,links:Object.fromEntries(ids.map(id=>{
          const link=links.find(l=>l.id===id)
          return [id,link ? [link.source,link.target] as [string,string] : value.links![id]]
        }))})}/>
    </Form.Item>
  </div>
}

function SuggestSource({form,snapshot,onApply,disabled}:{
  form:FunctionForm;snapshot:SceneSnapshot;onApply:(content:string)=>void;disabled:boolean
}) {
  const [visible,show] = useState(false)
  const [instruction,setInstruction]=useState('')
  const [suggestion,setSuggestion]=useState<{content:string;model_name:string}>()
  const [pending,setPending]=useState(false)
  const [error,setError]=useState('')
  const controller=useRef<AbortController>()
  useEffect(()=>()=>controller.current?.abort(),[])
  const close = () => {
    controller.current?.abort()
    setPending(false)
    setSuggestion(undefined)
    setError('')
    show(false)
  }
  const generate = async ()=>{
    const ctrl = new AbortController()
    controller.current = ctrl
    setPending(true)
    setError('')
    setSuggestion(undefined)
    try {
      const result=await api.suggestFunction({code:form.code,scene_id:form.scene_id,scene_revision:snapshot.scene.revision!,
        instruction:instruction.trim(),input_fields:form.input_fields,content:form.content},ctrl.signal)
      if (!ctrl.signal.aborted) setSuggestion(result)
    } catch(err) { if (!ctrl.signal.aborted) setError(errorText(err)) }
    finally { if (!ctrl.signal.aborted) setPending(false) }
  }
  return <>
    <Button size="small" disabled={disabled} onClick={()=>show(true)}>AI 草拟</Button>
    <Modal visible={visible} title="AI 草拟函数" style={{width:'min(720px,96vw)'}} autoFocus focusLock onCancel={close}
      okText="采用草稿" okButtonProps={{disabled:!suggestion?.content || pending}}
      onOk={()=>{ if (suggestion) onApply(suggestion.content); close() }}>
      <p>将场景信息、现有源码、参数和指令交给当前模型。请核对返回内容，采用后只替换编辑区源码。</p>
      <Input.TextArea rows={3} disabled={pending} value={instruction} aria-label="草拟需求"
        placeholder="描述要核算的事实、方案约束，以及不满足时的提示。"
        onChange={text=>{setInstruction(text);setSuggestion(undefined)}}/>
      <Button type="primary" loading={pending} disabled={!instruction.trim()} onClick={()=>void generate()}>
        {suggestion ? '重新生成' : '生成源码'}
      </Button>
      {error && <ErrorBanner>{error}</ErrorBanner>}
      {suggestion && <div><p>{suggestion.model_name} · 未执行、未保存</p><pre className="fn-readout">{suggestion.content}</pre></div>}
    </Modal>
  </>
}

function PythonGuide({code}:{code:string}) {
  return <details className="fn-guide">
    <summary>查看受限 Python 写法与返回格式</summary>
    <p><code>snapshot</code> 提供 scene、objects、links、models、metrics。对象含 id、type、properties。</p>
    <p><code>arguments</code> 含现场参数和 operation。prepare 返回 facts 与 instructions。validate 检查 proposal，违规时可抛出 ValueError。</p>
    <pre className="fn-readout">{starterCode(code)}</pre>
    <p>支持局部变量、if、for、字典、列表、比较和基本运算。方法限 get、keys、values、items、append，内置函数限 sum、len、min、max、abs、round、int、float、str、bool、sorted。禁用导入、外部调用、while 和其他函数定义。</p>
  </details>
}

interface Props {
  initial?:OntologyFunction
  rows:OntologyFunction[]
  scenes:Scene[]
  runs:Run[]
  sceneId?:string
  showTrial:boolean
  onReplace:(fn:OntologyFunction)=>void
  onCancel:()=>void
}
export function FunctionEditor({initial,rows,scenes,runs,sceneId,onReplace,onCancel,showTrial}:Props) {
  const available = scenes.filter(s=>s.revision)
  const origin = available.find(s=>s.id===(initial?.scene_id || sceneId)) ?? (!initial && !sceneId ? available[0] : undefined)
  const [form,setForm]=useState(()=>functionForm(origin?.id ?? '',initial,baseFunction(rows,origin,initial?.base_function)))
  const [screen,setScreen]=useState<'edit'|'trial'>(showTrial ? 'trial' : 'edit')
  const [dirty,setDirty]=useState(false)
  const [saving,setSaving]=useState(false)
  const [error,setError]=useState('')
  const [attempt,retry]=useState(0)
  const [snapshot,setSnapshot]=useState<SceneSnapshot>()
  const [readError,setReadError]=useState('')
  const scene=available.find(s=>s.id===form.scene_id)
  const base = baseFunction(rows,scene,initial?.base_function)
  const saved = initial?.status==='draft' && !dirty
  const change=(patch:Partial<FunctionForm>)=>{
    setForm({...form,...patch})
    setDirty(true)
    setError('')
  }
  useEffect(()=>{
    setSnapshot(undefined)
    setReadError('')
    if (!scene?.revision) return
    const ctrl=new AbortController()
    api.snapshot(scene.id,scene.revision,ctrl.signal).then(data=>{
      if (ctrl.signal.aborted) return
      if (data.scene.id!==scene.id || data.scene.revision!==scene.revision) throw new Error('场景已变化，请刷新后再试。')
      setSnapshot(data)
    }).catch(err=>{if (!ctrl.signal.aborted) setReadError(errorText(err))})
    return ()=>ctrl.abort()
  },[scene?.id,scene?.revision,attempt])
  useEffect(()=>{
    if (!dirty) return
    const before = (event:BeforeUnloadEvent) => { event.preventDefault(); event.returnValue='' }
    const navigate = (event:MouseEvent) => {
      if (!(event.target instanceof Element) || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
      const link = event.target.closest('a')
      if (!link || link.target==='_blank' || !link.hash || link.hash===window.location.hash) return
      if (!window.confirm('离开后会丢失尚未保存的编辑，确认离开？')) {
        event.preventDefault()
        event.stopPropagation()
      }
    }
    window.addEventListener('beforeunload',before)
    document.addEventListener('click',navigate,true)
    return ()=>{
      window.removeEventListener('beforeunload',before)
      document.removeEventListener('click',navigate,true)
    }
  },[dirty])
  const save = async () => {
    const failure=formError(form,base?.input_fields)
    if (failure) return setError(failure)
    if (!initial && rows.some(item=>item.code===form.code)) return setError('该编码已有函数，请使用新编码或编辑原函数。')
    setError('')
    setSaving(true)
    try {
      const {code,...input}=form
      const fn = await api.saveFunction(code,{...input,name:input.name.trim()})
      setForm(functionForm(fn.scene_id!,fn,base))
      setDirty(false)
      setScreen('trial')
      onReplace(fn)
      Message.success('草稿已保存，请使用当前场景调试。')
      window.scrollTo(0,0)
    } catch(err) { setError(errorText(err)) }
    finally { setSaving(false) }
  }
  const cancel=()=>{
    if (!dirty || window.confirm('离开后会丢失尚未保存的编辑，确认离开？')) onCancel()
  }
  if (!available.length) return <>
    <button className="fn-back" onClick={onCancel}><IconArrowLeft/>业务函数</button>
    <Panel title="新建函数"><Empty>请先在<a href="#ontology/scenes">业务场景</a>中发布一个场景，再新建函数。</Empty></Panel>
  </>
  return <>
    <button className="fn-back" onClick={cancel} disabled={saving}><IconArrowLeft/>返回{initial?.status==='published' ? '函数详情' : '业务函数'}</button>
    <div className="page-actions">
      <div>
        <h2>{initial ? form.name || initial.name : '新建函数'}</h2>
        <p>{initial ? '基于版本 '+initial.version : '仅在所选场景生效'} · {dirty ? '有未保存的修改' : initial?.status==='draft' ? '草稿已保存' : '编辑草稿'}</p>
      </div>
      <div className="toolbar">
        <Button type={screen==='edit'?'outline':'secondary'} aria-pressed={screen==='edit'} disabled={saving} onClick={()=>setScreen('edit')}>编辑草稿</Button>
        <Button type={screen==='trial'?'outline':'secondary'} aria-pressed={screen==='trial'} disabled={!saved} onClick={()=>setScreen('trial')}>场景调试</Button>
        {screen==='edit' && <Button type="primary" loading={saving} disabled={!snapshot || !dirty} onClick={()=>void save()}>保存草稿</Button>}
      </div>
    </div>
    {error && <ErrorBanner>{error}</ErrorBanner>}
    {screen==='trial' && saved ? <FunctionTrialPanel fn={initial} runs={runs} snapshot={snapshot}
          onReplace={onReplace} onEdit={()=>setScreen('edit')}/>
      : <Form layout="vertical" disabled={saving}>
        <div className="fn-layout">
          <Panel title="函数定义" className="fn-definition">
            <div className="form-grid">
              <Form.Item label="函数名称" required>
                <Input value={form.name} aria-label="函数名称" placeholder="填写业务含义" onChange={name=>change({name})}/>
              </Form.Item>
              <Form.Item label="函数编码" required>
                <Input value={form.code} aria-label="函数编码" placeholder="与 Python 函数名一致" disabled={!!initial}
                  onChange={code=>change({code,content:form.content===starterCode(form.code) ? starterCode(code) : form.content})}/>
              </Form.Item>
            </div>
            <Form.Item label="函数说明">
              <Input.TextArea rows={2} value={form.description} aria-label="函数说明" placeholder="说明核算内容和违规时的处理方式" onChange={description=>change({description})}/>
            </Form.Item>
            <div className="fn-caption"><h4>Python 源码</h4>
              {snapshot && <SuggestSource form={form} snapshot={snapshot} disabled={!form.code || saving}
                onApply={content=>change({content})}/>}
            </div>
            <textarea className="fn-code" aria-label="Python 源码" spellCheck={false} rows={11} disabled={saving}
              value={form.content} onChange={event=>change({content:event.target.value})}/>
            <PythonGuide code={form.code}/>
          </Panel>
          <aside>
            <Panel title="调试场景">
              <Select aria-label="业务场景" value={form.scene_id || undefined} disabled={!!initial}
                placeholder="选择已发布场景" options={available.map(s=>({value:s.id,label:s.name}))}
                onChange={scene_id=>change({scene_id,dependencies:{},input_fields:form.input_fields?.map(f=>({...f,object_type:undefined}))})}/>
              {scene && <p>发布版 · <code>{scene.revision?.slice(0,12)}</code></p>}
              {base && <p className="fn-note">保留内置核验「{base.name}」。此函数可增加约束，无法放宽原有约束。</p>}
              {snapshot && <ParameterEditor fields={form.input_fields ?? []} snapshot={snapshot} base={base} onChange={input_fields=>change({input_fields})}/>}
            </Panel>
            {snapshot && <Panel><DependencyEditor value={form.dependencies ?? {}} snapshot={snapshot} onChange={dependencies=>change({dependencies})}/></Panel>}
          </aside>
        </div>
        <div className="fn-footer">
          <span>保存草稿后可调试。重新保存会清空此前的调试结果。</span>
          <Button type="primary" loading={saving} disabled={!snapshot || !dirty} onClick={()=>void save()}>保存并调试</Button>
        </div>
      </Form>}
    {readError && <ErrorBanner action={<Button onClick={()=>retry(attempt+1)}>重试</Button>}>{readError}</ErrorBanner>}
    {!readError && scene && !snapshot && <Spin/>}
  </>
}
