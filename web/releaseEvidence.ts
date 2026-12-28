import { createHash } from 'node:crypto'
import { lstatSync, readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import type { Plugin } from 'vite'
import {projectRecording, readRecordings} from './recordedAnswers.ts'

// Only this immutable export layout is allowed. No request or manifest field
// supplies a filename. The HTML is never served as a document on this origin.
const names = ['index.html', 'replay.json', 'test-report.json', 'source.zip'] as const
type Files = Record<typeof names[number] | 'run-manifest.json',Buffer>
const validId = /^[a-zA-Z0-9_-]{1,96}$/
const hash = (data:Buffer) => createHash('sha256').update(data).digest('hex')
const prefix = 'release-evidence/'

// Explain one observed trade-off, without copying the requirement, private
// reasoning or any entity names from the replay into the list endpoint.
export function dispatchStory(network:any, policy:any, candidate:any, comparison:any) {
  const unit=policy.unit
  const conditions=[
    network.delay>0 ? '统一延误 '+network.delay+' 分钟' : '',
    network.blocked?.length ? '中断 '+network.blocked.length+' 条线路' : '',
    network.closed?.length ? '停用 '+network.closed.length+' 处'+policy.destination : '',
  ].filter(Boolean).join('，')
  const lead=conditions ? conditions+'。' : ''
  const plans=comparison?.plans ?? []
  const decision=comparison?.decision
  const base=plans.find((p:any)=>p.id===decision?.based_on)
  const count=(p:any)=>p?.verified?.['完成量']
  if(base?.assignments && candidate?.assignments && Number.isFinite(count(base)) && Number.isFinite(count(candidate))) {
    const changes=Object.keys(network.jobs).filter(id=>base.assignments[id]!==candidate.assignments[id]).length
    const delta=count(candidate)-count(base)
    const result=delta ? '，比原提案'+(delta>0?'多':'少')+'分配 '+Math.abs(delta)+' '+unit : '，分配总量不变'
    return lead+'裁决调整了 '+changes+' 项去向'+result+'。在图上对照两份提案与最终名单。'
  }
  if(decision?.operator==='agent-vote' && plans.length===2 && plans.every((p:any)=>Number.isFinite(count(p)))) {
    const votes=plans.map((p:any)=>comparison.votes?.[p.id])
    const selected=plans.find((p:any)=>p.id===decision.option_id)
    if(selected && votes.every(Number.isSafeInteger)) {
      return lead+'两案分别分配 '+plans.map(count).join(' 和 ')+' '+unit+'，'+comparison.votes[decision.option_id]+
        ' 位评审员支持 '+selected.proposer+' 的方案。打开方案对照查看取舍。'
    }
  }
  return lead+'在图上模拟停用'+policy.destination+'或中断线路，核对待分配的'+policy.item+'与原因。'
}

function readSnapshot(html:Buffer,scene:string,revision:string) {
  const match=/<script type="application\/json" id="scene-snapshot">([\s\S]*?)<\/script>/.exec(html.toString('utf8'))
  if(!match)return
  const snap=JSON.parse(match[1])
  if(snap.scene?.id!==scene || snap.scene?.revision!==revision)throw new Error('预览场景与清单不符')
  return snap
}

// Build a small diagram from the actual published result. This never evaluates
// application JavaScript, imports a ZIP, or copies raw object data to the index.
export function previewData(html:Buffer,scene:string,revision:string,ids?:string[]) {
  const snap=readSnapshot(html,scene,revision)
  if(!snap)return
  const experience=snap.scene.delivery?.experience
  if(!experience)return
  const proof=snap.verified_delivery
  const network=proof?.network
  const plan=proof?.candidate?.assignments || {}
  const theme=['teal','amber','indigo'].includes(experience.theme)?experience.theme:'teal'
  const common={title:String(experience.title),theme,roles:experience.roles.length,charts:snap.analysis_charts?.length||0}
  if(network) {
    const p=snap.scene.delivery.dispatch
    const points=Object.entries({...network.origins,...network.hubs})
    const nodes=points.map(([k,v]:[string,any])=>({x:v.x,y:v.y,hub:Object.hasOwn(network.hubs,k)}))
    const indices=new Map(points.map(([k],i)=>[k,i]))
    const weights=new Map<string,number>()
    for(const [k,v] of Object.entries(plan)) {
      const job=network.jobs[k]
      const edge=job.routes[String(v)]
      weights.set(edge,(weights.get(edge)||0)+job.qty)
    }
    const edges=[...weights].map(([k,weight])=>[indices.get(network.lanes[k].origin),indices.get(network.lanes[k].hub),weight])
    const total=Object.values(network.jobs).reduce<number>((n,j:any)=>n+j.qty,0)
    return {...common,nodes,edges,water:experience.water,
      story:dispatchStory(network,p,proof.candidate,snap.case_comparison),
      number:proof.candidate.served+' / '+total+' '+p.unit,
      metric:'已分配', detail:Object.keys(network.lanes).length+' 条线路 · '+Object.keys(network.hubs).length+' 个'+p.destination}
  }
  if(!Array.isArray(ids))return
  const subjects=new Set(snap.links.filter((e:any)=>e.type==='subject').map((e:any)=>e.target))
  const downstream=[...new Set(snap.links.filter((e:any)=>e.type==='downstream'&&subjects.has(e.source)).map((e:any)=>e.target))]
  const companies=new Set(ids)
  const paths=downstream.map(key=>new Set<string>(snap.links.filter((e:any)=>e.type==='operates'&&e.target===key&&companies.has(e.source)).map((e:any)=>e.source)))
  const rows=paths.map(path=>path.size)
  const overlap=[...companies].filter(k=>paths.filter(path=>path.has(k)).length>1).length
  const bars=rows.sort((a,b)=>b-a).slice(0,8)
  return {...common,bars,number:companies.size+' 家',
    story:paths.length ? (overlap?overlap+' 家企业同时关联多种下游产品。':'')+'展开经营路径核对企业，调整原料涨幅与成本占比，试算影响范围。':undefined,
    metric:'候选企业',detail:rows.length ? rows.length+' 种下游产品 · '+rows.reduce((a,b)=>a+b,0)+' 条经营路径':String(experience.region)}
}

// Check the developer module actually embedded in the page. The offline
// verifier independently checks the archived file and reconstructs the page.
export function moduleProof(html:Buffer, replay:any) {
  const latest = (id:string) => replay.artifacts.filter((a:any)=>a.artifact_id===id)
    .sort((a:any,b:any)=>b.version-a.version)[0]?.content
  if(latest('AgentManifest')?.record_validation!=='primary-set/v1')return
  const snapshot=readSnapshot(html,replay.run.scene_id,replay.run.scene_revision)
  const implementation=latest('implementation')
  const js=implementation?.source_files?.['src/app.js']
  if(!snapshot || typeof js!=='string' || !js.trim() || /<\/script/i.test(js) ||
      !html.toString('utf8').includes('<script>'+js.replace(/\r\n?/g,'\n')+'</script>'))
    throw new Error('交付应用未使用回放对应的开发脚本')
  const events=replay.events.filter((e:any)=>e.payload?.task_id==='implementation')
  const last=(type:string)=>events.filter((e:any)=>e.type===type).at(-1)
  const start=last('task_started'), response=last('model_response'), done=last('task_completed')
  const patch=events.filter((e:any)=>e.type==='mcp_result' && e.payload.tool==='repo_apply_patch').at(-1)
  if(!(start?.seq<response?.seq && response?.seq<patch?.seq && patch?.seq<done?.seq) ||
      response.payload.http_status!==200 || response.payload.output_schema!=='CodeChange' ||
      response.payload.attempt!==start.payload.attempt || done.payload.attempt!==start.payload.attempt ||
      patch.payload.ok!==true || !implementation.source_revision ||
      patch.payload.result?.source_revision!==implementation.source_revision ||
      !patch.payload.result?.files?.includes('src/app.js'))
    throw new Error('缺少本次开发提交对应的模型响应或写入记录')
  const charts=snapshot.analysis_charts??[], design=latest('design')?.charts??[]
  if(charts.length!==design.length || !charts.every((c:any,i:number)=>
    ['axis','measure','sort','style'].every(k=>c[k]===design[i]?.[k])))
    throw new Error('专题分析选择与架构记录不一致')
  const data = Buffer.from(js)
  return {hash:hash(data), bytes:data.length, response:response.seq, patch:patch.seq,
    charts:charts.map((c:any)=>String(c.title))}
}

export function verifiedCase(sceneId:string, runId:string, files:Files, capture?:unknown) {
  const manifest = JSON.parse(files['run-manifest.json'].toString('utf8'))
  if (!validId.test(sceneId) || !validId.test(runId) || manifest.run_id !== runId || manifest.scene_id !== sceneId ||
      manifest.status !== 'completed' || typeof manifest.scene_revision !== 'string' ||
      !manifest.files || Object.keys(manifest.files).length !== names.length ||
      !names.every(name => manifest.files[name] === hash(files[name]))) throw new Error('案例清单或摘要不符')
  const replay = JSON.parse(files['replay.json'].toString('utf8'))
  const report = JSON.parse(files['test-report.json'].toString('utf8'))
  const run = replay.run
  if (run?.id !== runId || replay.manifest?.run_id !== runId || run.scene_id !== sceneId ||
      run.status !== 'completed' || run.scene_revision !== manifest.scene_revision ||
      !manifest.source_revision || run.source_revision !== manifest.source_revision ||
      !Array.isArray(replay.events) || !replay.events.every((e:any,i:number) => e.seq === i+1 && e.run_id === runId) ||
      replay.events.at(-1)?.type !== 'run_completed' || replay.events.at(-1)?.payload?.source_revision !== run.source_revision ||
      ![report,replay.artifacts,replay.conflicts].every(rows => Array.isArray(rows) && rows.every(r=>r.run_id === runId)) ||
      !report.filter((r:any)=>r.artifact_id === 'TestReport').at(-1)?.content?.ok) throw new Error('案例运行或验收报告不一致')
  const scenario = replay.artifacts.find((a:any) => a.artifact_id === 'requirements')?.content?.scenario
  const artifact = (id:string) => replay.artifacts.filter((a:any) => a.artifact_id === id).at(-1)?.content
  const fn = artifact('AgentManifest')?.function_definition
  // Different runs can pin the same scene and function with different limits.
  // Show public numeric controls only, never source, hidden fields or object IDs.
  let conditions: string | undefined
  let outcome: string | undefined
  if (fn?.origin === 'user' && fn.scene_id === sceneId && fn.revision === run.validation?.function?.revision &&
      fn.code === run.validation?.function?.code && Array.isArray(fn.input_fields)) {
    conditions = fn.input_fields.flatMap((field:any) => {
      const value = run.function_inputs?.[field.code]
      return !field.hidden && ['integer','number'].includes(field.type) && Number.isFinite(value)
        ? [String(field.label || field.code) + ' ' + value] : []
    }).join(' · ') || undefined
    const selected = artifact('design')?.decision?.option_id
    const result = selected && artifact(selected)?.summary
    if (typeof result === 'string' && result) outcome = result
  }
  const recordings = capture && projectRecording(capture,manifest,
    readSnapshot(files['index.html'],sceneId,run.scene_revision)?.scene.delivery?.experience?.roles)
  const filename = (recordings ? hash(Buffer.concat([files['run-manifest.json'],Buffer.from(JSON.stringify(recordings))]))
    : hash(files['run-manifest.json'])) + '.json'
  const preview=previewData(files['index.html'],sceneId,run.scene_revision,artifact('TestReport')?.observed?.candidate_ids)
  const summary = {filename,sceneId,runId,revision:run.scene_revision,requirement:String(run.requirement || ''),preview,
    method:artifact('design')?.decision?.operator,
    events:replay.events.length, modelCalls:replay.events.filter((e:any)=>e.type==='model_request').length,
    name: typeof scenario === 'string' ? scenario : sceneId, discuss:run.discuss, decisionMode:run.decision_mode, conditions, outcome}
  const proof = moduleProof(files['index.html'], replay)
  const payload = JSON.stringify({manifest, report, proof, recordings, replay:files['replay.json'].toString('utf8'),
    application:files['index.html'].toString('base64'), source:files['source.zip'].toString('base64')})
  return {summary, payload}
}

export function collectEvidence(root:string) {
  const output = new Map<string,string>()
  const cases = []
  let rejected = 0
  const stat = lstatSync(root,{throwIfNoEntry:false})
  if (stat && !stat.isDirectory()) rejected++
  if (stat?.isDirectory()) {
    const recordings=readRecordings(root)
    for (const scene of readdirSync(root,{withFileTypes:true})) {
      if (!scene.isDirectory() || !validId.test(scene.name)) continue
      const parent = join(root,scene.name)
      for (const run of readdirSync(parent,{withFileTypes:true})) {
        if (!run.isDirectory() || !validId.test(run.name)) continue
        try {
          const folder = join(parent,run.name)
          const files = Object.fromEntries(['run-manifest.json', ...names].map(name => {
            const path = join(folder,name)
            const file = lstatSync(path)
            if (!file.isFile() || file.nlink !== 1) throw new Error('仅接受普通文件')
            return [name,readFileSync(path)]
          })) as Files
          const item = verifiedCase(scene.name,run.name,files,recordings?.[run.name])
          cases.push(item.summary)
          output.set(prefix + item.summary.filename,item.payload)
        } catch { rejected++ }
      }
    }
  }
  const rank=(theme:string)=>({teal:0,amber:1,indigo:2} as Record<string,number>)[theme]??3
  cases.sort((a,b)=>rank(a.preview?.theme)-rank(b.preview?.theme)||a.sceneId.localeCompare(b.sceneId))
  output.set(prefix+'catalog.json',JSON.stringify({cases,rejected}))
  return output
}

export function releaseEvidence(root:string):Plugin {
  return {
    name:'release-evidence',
    configureServer(server) {
      let files = collectEvidence(root)
      server.middlewares.use((req,res,next) => {
        const path = req.url?.split('?',1)[0] ?? ''
        if (!path.startsWith('/'+prefix)) return next()
        if (path==='/'+prefix+'catalog.json'&&req.method==='GET') files=collectEvidence(root)
        const content = files.get(path.slice(1))
        if (!content || !['GET','HEAD'].includes(req.method ?? '')) {
          res.writeHead(404).end()
          return
        }
        res.writeHead(200,{'Content-Type':'application/json; charset=utf-8','X-Content-Type-Options':'nosniff',
          'Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; sandbox"})
        res.end(req.method === 'HEAD' ? undefined : content)
      })
    },
    generateBundle() {
      for (const [fileName,source] of collectEvidence(root)) this.emitFile({type:'asset',fileName,source})
    },
  }
}
