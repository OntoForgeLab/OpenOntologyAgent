import {fileURLToPath} from 'node:url'
import {resolve} from 'node:path'
import {releaseEvidence} from './releaseEvidence.ts'
import {defineConfig, loadEnv} from 'vite'
import react from '@vitejs/plugin-react'
import {agentCardNavigation} from './agentCardNavigation.ts'

const ontology = process.env.VITE_ONTOLOGY_ORIGIN || 'http://127.0.0.1:18081'
const agent = process.env.VITE_AGENT_ORIGIN || 'http://127.0.0.1:18082'
const proxy = {
  // Preserve the browser Host so same-origin checks compare it to the real Origin.
  '/api/ontology': { target: ontology, changeOrigin:false },
  '/api/agent': agent,
  '/a2a': agent,
  '/mcp': agent,
  '/demo': agent,
}

const projectRoot = fileURLToPath(new URL('../', import.meta.url))

export default defineConfig(({mode}) => {
  const env = loadEnv(mode, projectRoot, 'WORKBENCH_EVIDENCE_DIR')
  const examples = resolve(projectRoot, env.WORKBENCH_EVIDENCE_DIR || 'examples')
  return {
    // Cache React independently of changes to the application and its scenario data.
    build: {
      rolldownOptions: {
        output: {
          codeSplitting: { groups: [
            { name: 'react-runtime', test: /[\\/]node_modules[\\/](?:react|react-dom|scheduler)[\\/]/ },
          ] },
        },
      },
    },
    plugins: [react(), releaseEvidence(examples), {
      name: 'workbench-agent-card-navigation',
      configureServer(server) { server.middlewares.use(agentCardNavigation) },
      configurePreviewServer(server) { server.middlewares.use(agentCardNavigation) },
    }],
    server: {proxy},
    preview: {proxy},
  }
})
