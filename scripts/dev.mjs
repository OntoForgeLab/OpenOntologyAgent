import {spawn,spawnSync} from 'node:child_process'
import {resolve} from 'node:path'
import {existsSync} from 'node:fs'
import process from 'node:process'
import {setTimeout as delay} from 'node:timers/promises'

const root=resolve(import.meta.dirname,'..')
if(existsSync(resolve(root,'.env')))process.loadEnvFile(resolve(root,'.env'))
const args=process.argv.slice(2)
const children=[]
const port=(name,fallback)=>process.env[name]||fallback
const ontologyPort=port('ONTOLOGY_PORT','18081')
const agentPort=port('AGENT_PORT','18082')
const webPort=port('WEB_PORT','15173')
const ontologyOrigin=`http://127.0.0.1:${ontologyPort}`
const agentOrigin=`http://127.0.0.1:${agentPort}`
const publicOrigin=process.env.APP_PUBLIC_ORIGIN||`http://127.0.0.1:${webPort}`
const runsDir=resolve(root,process.env.RUNS_DIR||'data/workbench')
const catalogue=process.env.ONTOLOGY_DATA||resolve(root,'data/scene-packages')
const compiler=process.env.ONTOLOGY_CUBE_COMMAND||resolve(root,'ontology/semantic-runtime/run.sh')
const defaultDatabase=resolve(runsDir,'workbench.db')
process.env.WORKBENCH_DB=resolve(root,process.env.WORKBENCH_DB||defaultDatabase)
const identity=spawnSync(resolve(root,'.venv/bin/python'),[resolve(root,'scripts/delivery_identity.py')],{encoding:'utf8'})
if(identity.status!==0 || !/^[0-9a-f]{64}$/.test(identity.stdout.trim()))throw Error('无法生成运行版本摘要')
process.env.WORKBENCH_RUNTIME_SHA256=identity.stdout.trim()
let stopping=false
function launch(name,command,commandArgs,cwd,env={}){
  const child=spawn(command,commandArgs,{cwd,env:{...process.env,...env},stdio:'inherit',detached:process.platform!=='win32'})
  children.push(child)
  child.once('error',error=>{
    console.error(`[${name}] ${error.message}`)
    stop(1)
  })
  child.once('exit',(code,signal)=>{
    if(stopping)return
    console.error(`[${name}] 意外退出（${signal||code}），正在关闭工作台`)
    stop(code||1)
  })
}
function stop(code=0){
  if(stopping)return
  stopping=true
  process.exitCode=code
  for(const child of children.slice().reverse()){
    if(!child.pid)continue
    try{
      if(process.platform==='win32')child.kill('SIGTERM')
      else process.kill(-child.pid,'SIGTERM')
    }catch(error){
      if(error.code!=='ESRCH')throw error
    }
  }
  setTimeout(()=>process.exit(code),500).unref()
}
process.on('SIGINT',()=>stop());process.on('SIGTERM',()=>stop())

async function waitForHealth(name,origin){
  const deadline=Date.now()+60_000
  while(!stopping && Date.now()<deadline){
    try{
      const response=await fetch(`${origin}/health`,{signal:AbortSignal.timeout(1000)})
      if(response.ok){
        const body=await response.json()
        const health=body.data??body
        if(health.service===name && health.status==='ok')return
      }
    }catch{
      // Both backends initialize their stores before they start listening.
    }
    await delay(200)
  }
  if(!stopping)throw Error(`等待 ${name} 就绪超时（${origin}/health）`)
}

launch('ontology',resolve(root,'.venv/bin/python'),['-m','ontology'],root,{
  ONTOLOGY_DATA:catalogue,
  ONTOLOGY_ADDR:`127.0.0.1:${ontologyPort}`,
  ONTOLOGY_CUBE_COMMAND:compiler,
})
launch('agent-py',resolve(root,'.venv/bin/python'),['-m','uvicorn','app.main:app','--host','127.0.0.1','--port',agentPort],resolve(root,'agents'),{
  ONTOLOGY_BASE:ontologyOrigin,A2A_BASE_URL:agentOrigin,APP_PUBLIC_ORIGIN:publicOrigin,RUNS_DIR:runsDir,
})
try{
  await Promise.all([waitForHealth('ontology',ontologyOrigin),waitForHealth('agent-py',agentOrigin)])
  if(!stopping){
    console.log('本体与 Agent 服务均已就绪，正在启动工作台')
    launch('web','npm',['run','dev','--','--host','127.0.0.1','--strictPort','--port',webPort,...args],resolve(root,'web'),{
      VITE_ONTOLOGY_ORIGIN:ontologyOrigin,VITE_AGENT_ORIGIN:agentOrigin,
    })
  }
}catch(error){
  console.error(error.message)
  stop(1)
}
