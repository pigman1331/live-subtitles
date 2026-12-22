import { build } from 'esbuild';
import { cpSync, mkdirSync } from 'fs';
const out = '../docs';
mkdirSync(`${out}/ort`, { recursive: true });
await build({
  entryPoints: { app: 'app.js', worker: 'worker.js' }, outdir: out, bundle: true, format: 'esm', minify: true,
  target: 'safari16.4', conditions: ['browser', 'import', 'module'], platform: 'browser', legalComments: 'none',
});
for (const v of ['']) for (const e of ['mjs', 'wasm'])
  cpSync(`node_modules/onnxruntime-web/dist/ort-wasm-simd-threaded${v}.${e}`, `${out}/ort/ort-wasm-simd-threaded${v}.${e}`);
mkdirSync(`${out}/llm`, { recursive: true });
cpSync('node_modules/@wllama/wllama/esm/wasm/wllama.wasm', `${out}/llm/main.wasm`);
cpSync('node_modules/@wllama/wllama-compat/wasm/wllama.wasm', `${out}/llm/compat.wasm`);
for (const f of ['index.html', 'style.css', 'sw.js', 'manifest.webmanifest', 'mic-worklet.js', 'icon-180.png', 'icon-512.png']) cpSync(f, `${out}/${f}`);
