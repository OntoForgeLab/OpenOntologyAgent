import { useEffect, useState } from 'react'
import { Button, Drawer, Spin } from '@arco-design/web-react'
import { LoginForm } from './Login'
import { api, errorText, LoginRequired, type Agent, type Scene, type Team } from './api'
import type { Layer, Reference } from './applicationBridge'
import { ErrorBanner } from './components'
import { readReplayFile } from './replayFile'
import { RunForm } from './Runs'
import { taskFromCase, type TaskSeed } from './taskFromCase'

interface Draft {
  scene:Scene
  teams:Team[]
  agents:Agent[]
  seed:TaskSeed
}

export default function TaskFromCaseDrawer({reference,view,replay,close,signedIn,onLogin,onExpired}:{
  signedIn:boolean;onLogin:()=>void;onExpired:()=>void
  reference:Reference;view:Layer;replay?:string;close:()=>void
}) {
  const [draft,setDraft]=useState<Draft>()
  const [failure,fail]=useState('')
  const [attempt,retry]=useState(0)
  const [sending,setSending]=useState(false)
  const {scene:sceneId,id,source}=reference
  useEffect(()=>{
    if(!signedIn)return
    const ctrl=new AbortController()
    fail('')
    setDraft(undefined)
    async function prepare() {
      const [scenes,teams,agents,run]=await Promise.all([
        api.scenes(),api.teams(),api.agents(),source==='release'?readReplayFile(replay ?? '').run:api.run(id,ctrl.signal),
      ])
      if(ctrl.signal.aborted)return
      const scene=scenes.find(row=>row.id===sceneId)
      if(!run || run.id!==id || !scene)throw new Error('当前工作台没有此案例对应的场景，请先在本体中检查发布状态。')
      setDraft({scene,teams,agents,seed:taskFromCase(run,scene,view)})
    }
    prepare().catch(err=>{
      if(ctrl.signal.aborted)return
      if(err instanceof LoginRequired)onExpired()
      else fail(errorText(err))
    })
    return ()=>ctrl.abort()
  },[sceneId,id,source,replay,view,attempt,signedIn])
  return <Drawer visible width={signedIn ? "min(100vw, 880px)" : "min(100vw, 460px)"} title="从应用发起任务" footer={null} className="from-case-drawer"
    focusLock autoFocus maskClosable={false} closable={!sending} onCancel={()=>{if(!sending)close()}}>
    {!signedIn?<section className="case-login">
      <h3>登录研发工作台</h3>
      <p>登录后继续填写任务，当前应用和试算条件会保留。</p>
      <LoginForm label="登录并继续" onSuccess={onLogin}/>
    </section>:failure?<ErrorBanner action={<Button size="small" onClick={()=>retry(n=>n+1)}>重试</Button>}>{failure}</ErrorBanner>:draft?<>
      <p className="from-case-info">{draft.seed.notice} 确认点击“开始研发”后才会调用模型，原应用、裁决和回放保持不变。</p>
      <RunForm scenes={[draft.scene]} teams={draft.teams} agents={draft.agents} seed={draft.seed}
        onSending={setSending} onCancel={close} onCreated={newId=>{window.location.hash='#tasks/runs/'+encodeURIComponent(newId)}}/>
    </>:<Spin tip="核对应用与场景版本"/>}
  </Drawer>
}
