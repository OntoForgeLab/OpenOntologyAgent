import { Component, Suspense, type ReactNode } from 'react'
import { Button, Spin } from '@arco-design/web-react'
import { ErrorBanner } from './components'

/** Limit a missing or stale route chunk to the section that requested it. */
export class LazySection extends Component<{children:ReactNode}, {failed:boolean}> {
  state = {failed:false}
  static getDerivedStateFromError() { return {failed:true} }
  render() {
    if (this.state.failed) return <div className="page-notice" role="alert">
      <ErrorBanner action={<Button size="small" onClick={() => window.location.reload()}>重新加载</Button>}>
        页面未能打开。请检查连接后重新加载，或使用导航返回其他页面。
      </ErrorBanner>
    </div>
    return <Suspense fallback={<div className="loading" role="status"><Spin/> 正在加载页面</div>}>
      {this.props.children}
    </Suspense>
  }
}
