import assert from 'node:assert/strict'
import test from 'node:test'
import {createHash} from 'node:crypto'
import {collectEvidence,verifiedCase,releaseEvidence,dispatchStory,previewData,moduleProof} from '../releaseEvidence.ts'
import {projectRecording,verifiedRecordings} from '../recordedAnswers.ts'

test('only captures referenced by the release manifest are eligible',()=>{
  const rows={'run-1':{samples:[]}}
  const body=Buffer.from(JSON.stringify({format:'application-questions/v1',cases:rows}))
  const manifest={format:'platform-delivery/v3',files:{'application-questions.json':createHash('sha256').update(body).digest('hex')}}
  assert.deepEqual(verifiedRecordings(manifest,body),rows)
  assert.equal(verifiedRecordings(manifest,Buffer.concat([body,Buffer.from(' ')])),undefined)
  assert.equal(verifiedRecordings({format:manifest.format,files:{}},body),undefined)
  assert.equal(verifiedRecordings({...manifest,format:'older'},body),undefined)
})

test('recordings belong to the original case and question, with no extra request fields',()=>{
  const hash='a'.repeat(64)
  const manifest={scene_id:'test',scene_revision:'r1',files:{'index.html':hash}}
  const roles=[{id:'review',name:'复核',questions:['还有余量吗？']}]
  const answer={role:'复核',reply:'已用完。',scope:'交付快照',model_name:'model',model_version:1,
    evidence:[{title:'当前余量',detail:'0',id:'E1',internal:'omit'}],extra:'omit'}
  const sample={role_id:'review',question:'还有余量吗？',attempts:[{status:502},{status:200,answer}]}
  const capture={scene_id:'test',scene_revision:'r1',html_sha256:hash,samples:[sample]}
  const project=c=>projectRecording(c,manifest,roles)
  const result=project(capture)
  assert.equal(result[0].answer.reply,'已用完。')
  assert.deepEqual(result[0].results,['HTTP 502','返回解读'])
  assert(!JSON.stringify(result).includes('omit'))
  for(const edit of [
    c=>c.scene_revision='r2',c=>c.html_sha256='x',c=>c.scene_id='y',c=>c.samples.push(sample),
    c=>c.samples[0].question='无关问题',c=>c.samples[0].role_id='other',c=>c.samples[0].attempts=[],
    c=>c.samples[0].attempts[1].answer.scope='当前试算',c=>c.samples[0].attempts[1].answer.evidence=[]
  ]) {
    const copy=structuredClone(capture)
    edit(copy)
    assert.equal(project(copy),undefined)
  }
  const pending=structuredClone(capture)
  pending.samples[0].attempts=[{status:503}]
  assert.equal(project(pending)[0].answer,undefined)
  const only=structuredClone(capture)
  only.samples[0].attempts[1].answer={...answer,reply:'',interpretation_unavailable:true,
    table:{title:'余额',summary:'0',rows:[{label:'甲',value:'0',note:'已用完',extra:'omit'}]}}
  assert.equal(project(only)[0].answer.interpretation_unavailable,true)
  assert(!JSON.stringify(project(only)).includes('omit'))
})

test('published module is bound to its final response, tool write and selected chart',()=>{
  const js="throw Error('do not evaluate');\n"
  const chart={axis:'one',measure:'count',sort:'asc',style:'bars'}
  const snapshot={scene:{id:'a',revision:'v'},analysis_charts:[{...chart,title:'状态'}]}
  const body=Buffer.from('<script type="application/json" id="scene-snapshot">'+JSON.stringify(snapshot)+'</script><script>'+js+'</script>')
  const artifact=(artifact_id,content)=>({artifact_id,version:1,content})
  const event=(seq,type,payload)=>({seq,type,payload:{task_id:'implementation',attempt:2,...payload}})
  const replay={run:{scene_id:'a',scene_revision:'v'},artifacts:[
    artifact('AgentManifest',{record_validation:'primary-set/v1'}),
    artifact('design',{charts:[chart]}),
    artifact('implementation',{source_revision:'patch',source_files:{'src/app.js':js}}),
  ],events:[
    event(11,'task_started'),event(12,'model_response',{output_schema:'CodeChange',http_status:200}),
    event(13,'mcp_result',{tool:'repo_apply_patch',ok:true,result:{files:['src/app.js'],source_revision:'patch'}}),
    event(14,'task_completed'),
  ]}
  assert.deepEqual(moduleProof(body,replay),{hash:createHash('sha256').update(js).digest('hex'),response:12,patch:13,
    bytes:Buffer.byteLength(js),charts:['状态']})
  for(const mutate of [
    a=>a.artifacts[2].content.source_files['src/app.js']+=' ',
    a=>a.artifacts[1].content.charts[0].axis='two',
    a=>a.events[1].payload.attempt=1,
    a=>a.events[1].payload.output_schema='ExpertOffer',
    a=>a.events[2].payload.result.source_revision='unrelated',
    a=>a.events[2].payload.ok=false,
    a=>a.events.push(event(15,'task_started',{attempt:3})),
  ]) {
    const changed=structuredClone(replay)
    mutate(changed)
    assert.throws(()=>moduleProof(body,changed))
  }
  assert.equal(moduleProof(body,{artifacts:[]}),undefined)
})

test('gallery descriptions follow the verified proposal and actual decision instead of an expected winner',()=>{
  const network={jobs:{i:{},j:{},z:{}},delay:7,blocked:['L1'],closed:[]}
  const policy={unit:'个',destination:'节点',item:'任务'}
  const plans=[{id:'a',proposer:'甲',verified:{完成量:15},assignments:{i:'x',j:'x'}},
    {id:'b',proposer:'乙',verified:{完成量:12},assignments:{j:'y'}}]
  const changed={verified:{完成量:13},assignments:{z:'x',j:'y'}}
  const story=dispatchStory(network,policy,changed,{decision:{based_on:'b'},plans})
  assert.match(story,/统一延误 7 分钟，中断 1 条线路/)
  assert.match(story,/调整了 1 项去向，比原提案多分配 1 个/)
  const vote=(option_id)=>dispatchStory(network,policy,plans[1],{decision:{operator:'agent-vote',option_id},
    plans,votes:option_id==='a'?{a:2,b:1}:{a:0,b:3}})
  assert.match(vote('b'),/3 位评审员支持 乙/)
  assert.match(vote('a'),/2 位评审员支持 甲/)
  assert.doesNotMatch(dispatchStory(network,policy,{},{}),/调整了|评审员支持/)
})

test('a company on two product paths is counted once and unrelated and duplicate edges do not enlarge the preview',()=>{
  const snapshot={scene:{id:'impact',revision:'s',delivery:{experience:{theme:'indigo',title:'样例',roles:[]}}},
    links:[['subject','e','p'],['downstream','p','a'],['downstream','p','b'],
      ['operates','j','a'],['operates','j','b'],['operates','j','b'],['operates','k','other'],
      ['operates','outside','a']].map(([type,source,target])=>({type,source,target}))}
  const html=Buffer.from('<script type="application/json" id="scene-snapshot">'+JSON.stringify(snapshot)+'</script>')
  const preview=previewData(html,'impact','s',['j','j'])
  assert.equal(preview.number,'1 家')
  assert.deepEqual(preview.bars,[1,1])
  assert.match(preview.story,/1 家企业同时/)
  assert.throws(()=>previewData(html,'impact','mismatch',[]))
})

function fixture(prepare) {
  const run = {id:'run-1',status:'completed',scene_id:'sample',scene_revision:'revision',source_revision:'source'}
  const replay = {run,manifest:{run_id:run.id},events:[
    {run_id:run.id,seq:1,type:'run_created',payload:{}},
    {run_id:run.id,seq:2,type:'run_completed',payload:{source_revision:run.source_revision}}
  ],artifacts:[],conflicts:[]}
  prepare?.(replay)
  const files = {
    'index.html':Buffer.from('<html><script>alert(1)</script></html>'),
    'source.zip':Buffer.from('source'),
    'replay.json':Buffer.from(JSON.stringify(replay)),
    'test-report.json':Buffer.from(JSON.stringify([{run_id:run.id,artifact_id:'TestReport',content:{ok:true}}])),
  }
  const hashes = Object.fromEntries(Object.entries(files).map(([name,data])=>[name,createHash('sha256').update(data).digest('hex')]))
  return {...files, 'run-manifest.json':Buffer.from(JSON.stringify({...run,run_id:run.id,files:hashes}))}
}

test('no release archive means an empty catalogue', () => {
  const files = collectEvidence('./tests/non-existent-evidence')
  assert.deepEqual([...files.keys()],['release-evidence/catalog.json'])
  assert.deepEqual(JSON.parse([...files.values()][0]),{cases:[],rejected:0})
})

test('the case catalogue distinguishes pinned trials without copying hidden values', () => {
  const files = fixture(({run,artifacts})=>{
    const ref={code:'extra',revision:'v'}
    run.validation={function:ref}
    run.function_inputs={cap:0,private:77}
    artifacts.push({run_id:run.id,artifact_id:'AgentManifest',content:{function_definition:{
      ...ref,origin:'user',scene_id:'sample',input_fields:[
        {code:'cap',label:'上限',type:'integer'},{code:'private',type:'integer',hidden:true}
      ]}}},{run_id:run.id,artifact_id:'design',content:{decision:{option_id:'domain_plan'}}},
      {run_id:run.id,artifact_id:'domain_plan',content:{summary:'已核验'}})
  })
  const {summary}=verifiedCase('sample','run-1',files)
  assert.equal(summary.conditions,'上限 0')
  assert.equal(summary.outcome,'已核验')
})

test('only an encoded application is included in case data', () => {
  const files = fixture()
  const {summary,payload} = verifiedCase('sample','run-1',files)
  assert.match(summary.filename,/^[0-9a-f]{64}\.json$/)
  assert(!payload.includes('<script>'))
  assert.deepEqual(Buffer.from(JSON.parse(payload).application,'base64'),files['index.html'])
  assert.throws(()=>verifiedCase('../sample','run-1',files))
  assert.throws(()=>verifiedCase('sample','other',files))
})

test('changed files or unexpected manifest paths fail verification', () => {
  for (const name of ['index.html','source.zip','test-report.json','replay.json']) {
    assert.throws(()=>verifiedCase('sample','run-1',{...fixture(),[name]:Buffer.from('tampered')}))
  }
  const files = fixture()
  const manifest = JSON.parse(files['run-manifest.json'])
  manifest.files['../../.env']='ignored'
  assert.throws(()=>verifiedCase('sample','run-1',{...files,'run-manifest.json':Buffer.from(JSON.stringify(manifest))}))
})

test('development middleware looks up only generated JSON in a closed map', () => {
  let handler
  releaseEvidence('./tests/non-existent-evidence').configureServer({middlewares:{use:fn=>{handler=fn}}})
  for (const path of ['../.env','x/index.html','%2e%2e/%2e%2e/.env','source.zip','catalog.json']) {
    let code
    const res = {writeHead(status) { code = status; return res }, end() {}}
    handler({url:'/release-evidence/'+path, method:'GET'},res,()=>assert.fail('unexpected fallthrough'))
    assert.equal(code,path === 'catalog.json' ? 200 : 404)
  }
})

test('first launch serves an empty JSON catalogue without enabling writes', () => {
  let handle
  releaseEvidence('./tests/non-existent-evidence').configureServer({middlewares:{use:fn=>{handle=fn}}})
  const request = method => {
    const result = {}
    const response = {
      writeHead(code,headers) { Object.assign(result,{code,headers}); return response },
      end(body) { result.body = body }
    }
    handle({url:'/release-evidence/catalog.json',method}, response, ()=>assert.fail('unexpected fallthrough'))
    return result
  }
  const catalogue = request('GET')
  assert.match(catalogue.headers['Content-Type'],/^application\/json/)
  assert.equal(catalogue.headers['Cache-Control'],'no-store')
  assert.deepEqual(JSON.parse(catalogue.body), {cases:[], rejected:0})
  assert.equal(request('HEAD').body, undefined)
  assert.equal(request('POST').code,404)
})
