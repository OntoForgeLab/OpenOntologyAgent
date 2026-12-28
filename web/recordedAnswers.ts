import {createHash} from 'node:crypto'
import {lstatSync, readFileSync} from 'node:fs'
import {basename, dirname, join, resolve} from 'node:path'
import type {Answer, RecordedPrompt, Role} from './src/applicationBridge'

// Only a verified release can add a recording. The file never supplies
// paths, a model endpoint, a prompt for a new request or unfiltered metadata.
export function readRecordings(root:string) {
  if (!['examples','evidence'].includes(basename(resolve(root)))) return
  const read = (name:string) => {
    const path=join(dirname(resolve(root)),name)
    const stat=lstatSync(path)
    if(!stat.isFile()||stat.nlink!==1||stat.size>8*1024*1024)throw Error('无法读取问答实录')
    return readFileSync(path)
  }
  try {
    return verifiedRecordings(JSON.parse(read('delivery-manifest.json').toString('utf8')),read('application-questions.json'))
  } catch {
    // Optional. Older releases and development workbenches have no recording.
    return
  }
}

export function verifiedRecordings(manifest:any, bytes:Buffer) {
  if(manifest?.format!=='platform-delivery/v3' ||
      manifest.files?.['application-questions.json']!==createHash('sha256').update(bytes).digest('hex'))return
  const report=JSON.parse(bytes.toString('utf8'))
  if(report?.format!=='application-questions/v1'||!report.cases)return
  return report.cases
}

function text(value:unknown) {
  if(typeof value!=='string')throw Error('实录字段缺失')
  return value
}

function visibleAnswer(a:any, role:Role):Answer {
  if(a?.scope!=='交付快照'||a.role!==role.name||!Number.isSafeInteger(a.model_version)||a.model_version<1||
      !Array.isArray(a.evidence)||!a.evidence.length||a.evidence.length>6)throw Error('实录角色或引用不符')
  const answer:Answer={role:role.name,reply:text(a.reply),scope:a.scope,
    model_version:a.model_version,model_name:text(a.model_name),
    evidence:a.evidence.map((e:any)=>({id:text(e.id),title:text(e.title),detail:text(e.detail)}))}
  const t=a.table
  if(t)answer.table={title:text(t.title),summary:text(t.summary),
    rows:t.rows.map((row:any)=>({label:text(row.label),value:text(row.value),note:text(row.note)}))}
  if(a.interpretation_unavailable===true){
    if(!answer.table||answer.reply)throw Error('无对应的核对清单')
    answer.interpretation_unavailable=true
  }else if(!answer.reply.trim())throw Error('实录回答缺失')
  return answer
}

// A change to the HTML, role or exact question invalidates this case's set.
// Missing records or a rejected capture never prevent a user launching the app.
export function projectRecording(capture:any, manifest:any, roles?:Role[]):RecordedPrompt[]|undefined {
  if(!capture||!roles?.length||capture.scene_id!==manifest.scene_id||
     capture.scene_revision!==manifest.scene_revision||capture.html_sha256!==manifest.files['index.html'])return
  try {
    const expected=roles.flatMap(role=>role.questions.map(question=>({role,question})))
    if(!Array.isArray(capture.samples)||!expected.length||expected.length!==capture.samples.length)return
    return expected.map(({role,question},i)=>{
      const sample=capture.samples[i]
      const attempts=sample?.attempts
      if(role.id!==sample?.role_id||question!==sample.question||!Array.isArray(attempts)||
          !attempts.length||attempts.length>2)throw Error('实录与推荐问题不符')
      let answer:Answer|undefined
      const results=attempts.map((trial:any)=>{
        if(answer?.reply)throw Error('实录有重复回答')
        if([429,502,503,504].includes(trial.status))return 'HTTP '+trial.status
        if(trial.status!==200)throw Error('实录请求状态不符')
        answer=visibleAnswer(trial.answer,role)
        return answer.reply?'返回解读':'仅有清单'
      })
      return {roleId:role.id,question,results,answer}
    })
  }catch{return}
}
