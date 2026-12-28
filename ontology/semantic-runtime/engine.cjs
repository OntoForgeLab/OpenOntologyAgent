#!/usr/bin/env node
'use strict';

// When run as the IPC process, reserve stdout before loading Cube dependencies.
process.env.CUBEJS_DEV_MODE ??= 'false';
const protocolWrite = process.stdout.write.bind(process.stdout);
if (require.main === module) process.stdout.write = process.stderr.write.bind(process.stderr);
const {spawn} = require('node:child_process');
const path = require('node:path');
const readline = require('node:readline');
const {prepareCompiler, createQuery} = require('@cubejs-backend/schema-compiler');

const error = (message, code = 'semantic_query_invalid') => Object.assign(new Error(message), {code});
function convert(model, validationOnly, baseCube) {
  return new Promise((resolve, reject) => {
    const args = [path.join(__dirname, 'convert.py')];
    if (validationOnly) args.push('--validate-only');
    if (baseCube) args.push(`--base-cube=${baseCube}`);
    const child = spawn(process.env.SEMANTIC_PYTHON || 'python3', args, {
      env: {...process.env, PYTHONDONTWRITEBYTECODE: '1'}, stdio: ['pipe', 'pipe', 'pipe'],
    });
    const chunks = [];
    let size = 0, stderr = '';
    child.stdout.on('data', chunk => {
      size += chunk.length;
      if (size > 16 * 1024 * 1024) child.kill();
      else chunks.push(chunk);
    });
    child.stderr.on('data', chunk => { stderr = (stderr + chunk).slice(-4096); });
    child.on('error', cause => reject(error(cause.message, 'semantic_kernel_unavailable')));
    child.on('close', (code, signal) => {
      if (size > 16 * 1024 * 1024) return reject(error('converted model exceeds 16 MiB', 'semantic_model_invalid'));
      let result;
      try { result = JSON.parse(Buffer.concat(chunks).toString('utf8')); }
      catch { return reject(error(`converter failed (${signal || code}): ${stderr || 'invalid JSON output'}`, 'semantic_kernel_unavailable')); }
      if (result?.error && typeof result.error.code === 'string' && typeof result.error.message === 'string') return reject(error(result.error.message, result.error.code));
      if (code !== 0 || signal || !result || typeof result !== 'object') return reject(error(`converter failed (${signal || code}): ${stderr}`, 'semantic_kernel_unavailable'));
      resolve(result);
    });
    child.stdin.on('error', () => {});
    child.stdin.end(JSON.stringify(model));
  });
}

class SemanticEngine {
  async execute(operation, payload) {
    if (!['validate', 'compile'].includes(operation)) throw error('unknown operation');
    const converted = await convert(payload.model, operation === 'validate', payload.baseCube);
    if (operation === 'validate') return {diagnostics: converted.diagnostics};
    const files = Object.entries(converted.files).map(([fileName, content]) => ({fileName, content}));
    const compilers = prepareCompiler({localPath: () => __dirname, dataSchemaFiles: async () => files}, {adapter: 'sqlite'});
    try { await compilers.compiler.compile(); }
    catch (cause) { throw error(cause.message, 'semantic_model_invalid'); }
    const query = createQuery(compilers, 'sqlite', payload.options);
    const [sql, arguments_] = query.buildSqlAndParams();
    const aliases = query.aliasNameToMember;
    const columns = query.forSelect().filter(member => member.aliasName()).map(member => {
      const column = member.unescapedAliasName();
      return {column, name: aliases[column]};
    });
    return {sql, arguments: arguments_, columns, diagnostics: converted.diagnostics};
  }
}

async function main() {
  const engine = new SemanticEngine();
  const write = value => protocolWrite(JSON.stringify(value) + '\n');
  write({status: 'ready', protocolVersion: 2, engine: 'cube', engineVersion: require('@cubejs-backend/schema-compiler/package.json').version});
  for await (const line of readline.createInterface({input: process.stdin, crlfDelay: Infinity})) {
    if (!line.trim()) continue;
    let requestID = '';
    try {
      if (Buffer.byteLength(line) > 16 * 1024 * 1024) throw error('request exceeds 16 MiB');
      const request = JSON.parse(line);
      if (typeof request.requestID !== 'string' || !request.requestID) throw error('requestID must be a nonempty string');
      requestID = request.requestID;
      write({requestID, result: await engine.execute(request.operation, request.payload)});
    } catch (cause) {
      write({requestID, error: {code: cause.code || 'semantic_query_invalid', message: cause.message}});
    }
  }
}

if (require.main === module) main().catch(cause => { console.error(cause.message); process.exitCode = 1; });
module.exports = {SemanticEngine};
