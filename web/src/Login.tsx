import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  IconArrowLeft, IconCheck, IconEye, IconEyeInvisible, IconHistory, IconLock, IconRight, IconShareAlt, IconUser,
} from '@arco-design/web-react/icon'
import { consumeReturnTo, isAuthenticated, login, nextFromHash, SignInError } from './auth'
import { LanguageSwitch, useLanguage } from './Language'
import './login.css'

function destination(): string {
  return nextFromHash() || consumeReturnTo()
}

export function Login() {
  const {t, en} = useLanguage()
  const redirected = useRef(false)

  // 已登录用户（例如从案例卡再次进入登录地址）直接回到目标，不重复展示表单。
  useEffect(() => {
    if (redirected.current || !isAuthenticated()) return
    redirected.current = true
    window.location.hash = destination()
  }, [])

  return <div className="login-screen">
    <div className="login-blob login-blob--pink" aria-hidden="true"/>
    <div className="login-blob login-blob--blue" aria-hidden="true"/>
    <div className="login-blob login-blob--purple" aria-hidden="true"/>

    <LanguageSwitch/>
    <div className="login-grid">
      <section className="login-brand-panel" aria-label={t('OpenOntologyAgent 平台介绍')}>
        <a className="login-brand" href="#portal">
          <span className="login-brand-mark" aria-hidden="true"><IconShareAlt/></span>
          <span>OpenOntologyAgent</span>
        </a>
        <h1 className="login-brand-title">{en ? <>One ontology<br/>for all <span className="login-highlight">agents</span></> : <>同一套业务语义<br/>贯穿 <span className="login-highlight">Agent</span> 协作</>}</h1>
        <p className="login-brand-copy">{t('把业务对象、关系、指标和规则发布为一份本体快照。各角色据此拆解需求、核验证据并交付可运行的应用。')}</p>
        <ul className="login-narratives">
          <li><span><IconShareAlt aria-hidden="true"/></span><div><strong>{t('A2A 任务交接')}</strong><small>{t('角色之间按契约传递工件')}</small></div></li>
          <li><span><IconCheck aria-hidden="true"/></span><div><strong>{t('MCP 工具接入')}</strong><small>{t('统一调用外部能力与数据源')}</small></div></li>
          <li><span><IconHistory aria-hidden="true"/></span><div><strong>{t('全链路回放')}</strong><small>{t('每个结论都能追到原始依据')}</small></div></li>
        </ul>
      </section>

      <div className="login-stage">
        <section className="login-card" aria-labelledby="login-title">
          <span className="login-card__sheen" aria-hidden="true"/>
          <div className="login-card__header">
            <span className="login-mark" aria-hidden="true"><IconShareAlt/></span>
            <span className="login-card__brand">OpenOntologyAgent</span>
            <h2 className="login-title" id="login-title">{t('欢迎回来')}</h2>
            <p className="login-subtitle">{t('登录后进入研发工作台')}</p>
          </div>

          <LoginForm onSuccess={() => {
            redirected.current = true
            window.location.hash = destination()
          }}/>

          <a className="login-back" href="#portal"><IconArrowLeft aria-hidden="true"/> {t('返回门户')}</a>

          <ul className="login-capabilities" aria-label={t('平台能力')}>
            <li>{t('自主可控')}</li><li>{t('多 Agent 协同')}</li><li>{t('全链路可回溯')}</li>
          </ul>
        </section>
      </div>
    </div>
  </div>
}

export function LoginForm({onSuccess, label}: {onSuccess: () => void; label?: string}) {
  const {t, en} = useLanguage()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState<SignInError>()
  const [loading, setLoading] = useState(false)
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (loading) return
    const name = username.trim()
    if (!name || !password) {
      setError(new SignInError('请输入用户名和密码'))
      return
    }
    setLoading(true)
    setError(undefined)
    try {
      await login(name, password)
      onSuccess()
    } catch (reason) {
      setError(reason instanceof SignInError ? reason : new SignInError('登录失败，请重试'))
    } finally {
      setLoading(false)
    }
  }

  return <form className="login-form" onSubmit={submit} noValidate>
    <div className="login-field">
      <label htmlFor="login-username">{t('用户名')}</label>
      <div className="login-input-wrap">
        <span className="login-input-icon" aria-hidden="true"><IconUser/></span>
        <input id="login-username" name="username" className="login-input" type="text"
          autoComplete="username" placeholder={t('请输入用户名')} value={username}
          onChange={event => setUsername(event.target.value)}
          aria-invalid={Boolean(error)} aria-describedby={error ? 'login-error' : undefined} disabled={loading}/>
      </div>
    </div>

    <div className="login-field">
      <label htmlFor="login-password">{t('密码')}</label>
      <div className="login-input-wrap">
        <span className="login-input-icon" aria-hidden="true"><IconLock/></span>
        <input id="login-password" name="password" className="login-input login-input--password"
          type={showPassword ? 'text' : 'password'} autoComplete="current-password"
          placeholder={t('请输入密码')} value={password}
          onChange={event => setPassword(event.target.value)}
          aria-invalid={Boolean(error)} aria-describedby={error ? 'login-error' : undefined} disabled={loading}/>
        <button type="button" className="login-password-toggle"
          aria-label={showPassword ? t('隐藏密码') : t('显示密码')} aria-pressed={showPassword}
          onClick={() => setShowPassword(value => !value)}>
          {showPassword ? <IconEyeInvisible/> : <IconEye/>}
        </button>
      </div>
    </div>

    {error && <p className="login-error" id="login-error" role="alert" aria-live="assertive">{t(error.label)}{error.status && (en ? ` (${error.status})` : `（${error.status}）`)}</p>}

    <button type="submit" className="login-submit" disabled={loading} aria-busy={loading}>
      {loading ? <><span className="login-spinner" aria-hidden="true"/>{t('登录中…')}</> : <>{label ?? t('进入工作台')} <IconRight aria-hidden="true"/></>}
    </button>
  </form>
}
