import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import { LanguageProvider } from './Language'
import { isAuthenticated } from './auth'
import {appReference} from './applicationBridge'
import '@arco-design/web-react/dist/css/arco.css'
import './styles.css'
const ApplicationPage=React.lazy(()=>import('./ApplicationPage'))
function Root() {
  const [hash,setHash]=React.useState(location.hash)
  React.useEffect(()=>{
    const onHash=()=>setHash(location.hash)
    window.addEventListener('hashchange',onHash)
    return ()=>window.removeEventListener('hashchange',onHash)
  },[])
  const ref=appReference(hash)
  return ref && (ref.source === 'release' || isAuthenticated()) ? <React.Suspense fallback={<p role="status">加载交付应用…</p>}>
    <ApplicationPage key={hash} reference={ref}/>
  </React.Suspense> : <LanguageProvider><App/></LanguageProvider>
}
ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><Root/></React.StrictMode>)
