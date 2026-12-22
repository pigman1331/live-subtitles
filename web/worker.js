// 語音辨識＋翻譯，全部在裝置上執行
import { pipeline, env, Tensor } from '@huggingface/transformers';
import * as OpenCC from 'opencc-js/cn2t';

const toTW = OpenCC.Converter({ from: 'cn', to: 'twp' });
const GHOST = /(thanks? (you )?(so much )?for watching|subscribe to|subtitles? by|amara\.org|字幕[由by製提]|請不吝|请不吝|點贊|点赞|明鏡|明镜)/i;
let asr, mt, sticky = null;

async function load({ model, device, base }) {
  env.allowLocalModels = false;
  const v = device === 'webgpu' ? '.asyncify' : '';
  env.backends.onnx.wasm.wasmPaths = {
    mjs: `${base}ort/ort-wasm-simd-threaded${v}.mjs`, wasm: `${base}ort/ort-wasm-simd-threaded${v}.wasm`,
  };
  env.backends.onnx.wasm.numThreads = self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 2) : 1;
  const files = {};
  const progress_callback = (p) => {
    if (p.status !== 'progress' || !p.total) return;
    files[p.name + p.file] = [p.loaded, p.total];
    let a = 0, b = 0;
    for (const [x, y] of Object.values(files)) { a += x; b += y; }
    postMessage({ type: 'progress', loaded: a, total: b });
  };
  const gpu = device === 'webgpu';
  asr = await pipeline('automatic-speech-recognition', `onnx-community/whisper-${model}`, {
    device, progress_callback,
    dtype: gpu ? { encoder_model: 'fp32', decoder_model_merged: 'q4' } : { encoder_model: 'q8', decoder_model_merged: 'q8' },
  });
  mt = await pipeline('translation', 'Xenova/opus-mt-en-zh', { device: 'wasm', dtype: 'q8', progress_callback });
  await asr(new Float32Array(16000), { language: 'en', max_new_tokens: 4 }); // 暖機
}

async function detect(audio) {
  const { input_features } = await asr.processor(audio.subarray(0, 30 * 16000));
  const g = asr.model.generation_config;
  const { logits } = await asr.model({
    input_features, decoder_input_ids: new Tensor('int64', [BigInt(g.decoder_start_token_id)], [1, 1]),
  });
  const d = logits.data, off = d.length - logits.dims.at(-1);
  let best = 'en', top = -Infinity, sum = 0;
  const all = Object.entries(g.lang_to_id).map(([k, id]) => [k.slice(2, -2), Number(d[off + id])]);
  for (const [k, x] of all) if (x > top) { top = x; best = k; }
  for (const [, x] of all) sum += Math.exp(x - top);
  return { lang: best, p: 1 / sum };
}

// 把辨識出的碎片併成完整句子再翻譯，語意才連貫
function sentences(chunks, dur) {
  const out = [];
  for (const c of chunks) {
    const text = c.text.trim();
    if (!text || !/[\p{L}\p{N}]/u.test(text)) continue;
    const start = c.timestamp[0] ?? 0, end = Math.min(c.timestamp[1] ?? dur, dur);
    const last = out.at(-1);
    if (last && !/[.?!。？！]["'”’]?$/.test(last.src) && last.src.length < 90 && start - last.end < 1 && end - last.start < 9) {
      last.src += ' ' + text; last.end = end;
    } else out.push({ start, end: Math.max(end, start + 0.4), src: text });
  }
  return out.filter((s) => !(s.src.length < 60 && GHOST.test(s.src)));
}

async function run({ audio, lang }) {
  const dur = audio.length / 16000;
  if (!lang) {
    if (sticky?.p > 0.9) lang = sticky.lang;
    else {
      const d = await detect(audio);
      if (!sticky || d.p > sticky.p) sticky = d;
      lang = sticky.lang;
    }
  }
  const zh = lang === 'zh' || lang === 'yue';
  const r = await asr(audio, {
    language: lang, task: zh || lang === 'en' ? 'transcribe' : 'translate', return_timestamps: true,
    no_repeat_ngram_size: 5, max_new_tokens: 220,
  });
  const cues = sentences(r.chunks ?? [{ text: r.text, timestamp: [0, dur] }], dur);
  for (const c of cues) {
    if (zh) c.text = toTW(c.src);
    else {
      const [o] = await mt(c.src, { max_new_tokens: 128, no_repeat_ngram_size: 4 });
      c.text = toTW(o.translation_text).replace(/,/g, '，').replace(/\?/g, '？').replace(/!/g, '！').trim() || c.src;
    }
  }
  return { cues, lang };
}

self.onmessage = async ({ data }) => {
  try {
    if (data.type === 'load') { await load(data); postMessage({ type: 'ready' }); }
    if (data.type === 'reset') sticky = null;
    if (data.type === 'run') {
      const t = performance.now();
      const r = await run(data);
      postMessage({ type: 'result', id: data.id, ms: performance.now() - t, ...r });
    }
  } catch (e) {
    postMessage({ type: 'error', id: data.id, stage: data.type, message: String(e?.message ?? e) });
  }
};
