import { checkRef, ruleSource } from './configuration'
import { useRef, useState } from 'react'
import { Button, Descriptions, Input, Message, Modal } from '@arco-design/web-react'
import { IconUpload } from '@arco-design/web-react/icon'
import { api, errorText, type ModelDefinition, type Scene } from './api'

function JsonImport<Preview, Result>({
  label, previewFile, importFile, describe, onImported, sceneEffect,
}: {
  label: string
  previewFile: (value: unknown) => Promise<Preview>
  importFile: (value: unknown, preview: Preview) => Promise<Result>
  sceneEffect?: (preview: Preview) => string
  describe: (preview: Preview) => { label: string; value: string }[]
  onImported: (result: Result) => Promise<void>
}) {
  const input = useRef<HTMLInputElement>(null)
  const [pending, setPending] = useState<{ bundle: unknown; preview: Preview }>()
  const [busy, setBusy] = useState(false)
  const [copyId, setCopyId] = useState('')
  const effect = pending && sceneEffect?.(pending.preview)
  const copyOnly = effect === 'draft' || effect === 'historical' || effect === 'unchanged'

  const read = async (file: File) => {
    setBusy(true)
    try {
      const bundle: unknown = JSON.parse(await file.text())
      const preview = await previewFile(bundle)
      setCopyId('')
      setPending({ bundle, preview })
    } catch (error) {
      Message.error(error instanceof SyntaxError ? '请选择有效的 JSON 文件' : errorText(error))
    } finally {
      setBusy(false)
    }
  }
  const save = async () => {
    if (!pending || busy) return
    setBusy(true)
    try {
      if (copyId.trim() && sceneEffect) {
        const original = pending.bundle as { scene: Scene }
        const bundle = { ...original, scene: { ...original.scene, id: copyId.trim(), name: original.scene.name + '（副本）' } }
        const preview = await previewFile(bundle)
        if (sceneEffect(preview) !== 'create') throw new Error('此编码已有场景，请使用新的编码')
        setPending({ bundle, preview })
        setCopyId('')
        return
      }
      if (copyOnly) return
      const result = await importFile(pending.bundle, pending.preview)
      await onImported(result)
      setPending(undefined)
      Message.success(label + '已导入')
    } catch (error) {
      Message.error(errorText(error))
    } finally {
      setBusy(false)
    }
  }
  return <>
    <input ref={input} hidden type="file" accept=".json,application/json" aria-label={'选择' + label} onChange={event => {
      const file = event.target.files?.[0]
      event.target.value = ''
      if (file) void read(file)
    }}/>
    <Button icon={<IconUpload/>} loading={busy} onClick={() => input.current?.click()}>导入{label}</Button>
    <Modal title={'预览' + label} visible={Boolean(pending)} confirmLoading={busy}
      okButtonProps={{ disabled: copyOnly && !copyId.trim() }}
      okText={copyId.trim() ? '预览副本' : effect === 'update' ? '发布新版本' : '导入' + label}
      onOk={() => void save()} onCancel={() => !busy && setPending(undefined)}>
      {pending && <Descriptions column={1} data={describe(pending.preview)}/>}
      {effect && effect !== 'create' && <label>
        另存为新场景
        <Input value={copyId} onChange={setCopyId} disabled={busy} placeholder="填写新编码，保留原场景和草稿"/>
      </label>}
    </Modal>
  </>
}

export function ScenePackageImport({ onImported }: { onImported: (scene: Scene) => Promise<void> }) {
  const actions = {
    create: '新建并发布场景',
    unchanged: '与当前发布版本相同，无须更新。已有草稿保留。',
    update: '发布新版本，历史任务继续使用原版本。',
    draft: '同名场景有未发布修改。请先发布草稿，或用新编码另存。',
    historical: '已有此历史版本。可另存为新场景，当前发布版本将保留。',
  }
  return <JsonImport label="场景包" previewFile={api.previewPackage}
    sceneEffect={preview => preview.effect}
    importFile={(bundle, preview) => api.importPackage(bundle, preview.current_revision)} onImported={onImported}
    describe={preview => [
      { label: '业务场景', value: preview.scene.name },
      { label: '编码', value: preview.scene.id },
      { label: '导入结果', value: actions[preview.effect] },
      { label: '版本', value: [preview.current_revision, preview.revision].filter(Boolean).map(v => v?.slice(0, 10)).join(' → ') },
      ...(preview.changes?.length ? [{ label: '与发布版差异', value: preview.changes.join('、') }] : []),
      { label: '本体与数据', value: `${preview.model_count} 个模型 · ${preview.object_count} 个对象 · ${preview.link_count} 条链接 · ${preview.metric_count} 项指标` },
      { label: '团队', value: preview.scene.delivery?.team?.name || preview.scene.team_id || '运行时选用' },
      ...(preview.scene.delivery?.workspace ? [{label:'应用交互与验收',value:
        preview.scene.delivery.workspace.title + ' · ' + preview.scene.delivery.workspace.cases.length + ' 个用例'}] : []),
      {label:'规则来源',value:ruleSource(preview.scene)},
      ...(checkRef(preview.scene) ? [{label:'必检函数',value:
        checkRef(preview.scene)!.code + ' · ' + checkRef(preview.scene)!.revision.slice(0,12)}] : []),
    ]}/>
}

export function DomainModelImport({ onImported }: { onImported: (model: ModelDefinition) => Promise<void> }) {
  return <JsonImport label="领域模型" previewFile={api.previewModel} importFile={api.importModel} onImported={onImported}
    describe={model => [
      { label: '领域模型', value: model.name },
      { label: '版本', value: model.id + ' · ' + model.revision },
      { label: '模型结构', value: `${model.objects.length} 种对象 · ${model.links?.length ?? 0} 种关系 · ${model.metrics?.length ?? 0} 项指标` },
    ]}/>
}
