import { Input, BlobSource, ALL_FORMATS, AudioBufferSink } from 'mediabunny';
import { Wllama } from '@wllama/wllama';
import * as OpenCC from 'opencc-js/cn2t';

const toTW = OpenCC.Converter({ from: 'cn', to: 'twp' });
const LLM = 'https://huggingface.co/tencent/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-Q4_K_M.gguf';

const $ = (id) => document.getElementById(id);
const SR = 16000;
const iOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const mobile = iOS || /Android/.test(navigator.userAgent);
const mem = {};
const store = {
  get(k, d) { try { return localStorage.getItem(k) ?? mem[k] ?? d; } catch { return mem[k] ?? d; } },
  set(k, v) { mem[k] = String(v); try { localStorage.setItem(k, v); } catch {} },
};

// ---------- 引擎 ----------
let worker, readyFor = '', loading = null, seq = 0;
const waiting = new Map();

let llm = null, untested = false;

function ensureEngine() {
  const model = $('model').value, lite = $('mt').value === 'lite', key = `${model}/${lite}`;
  if (readyFor === key) return Promise.resolve();
  if (loading) return loading;
  loading = (async () => {
    readyFor = '';
    // 載入或第一次翻譯時被系統砍掉（記憶體不足）的話，下次開啟會自動改用輕巧版
    store.set('loading', lite ? model : 'llm');
    untested = true;
    navigator.storage?.persist?.().catch(() => {});
    if (lite) { await llm?.exit().catch(() => {}); llm = null; }
    await startWorker(model, lite);
    if (!lite && !llm) await startLLM();
    readyFor = key;
  })().catch((e) => { store.set('loading', ''); throw e; })
    .finally(() => { loading = null; $('progress').hidden = true; });
  return loading;
}

function progress(what, loaded, total) {
  $('progress').hidden = false;
  $('bar').value = loaded / total;
  say(`下載${what} ${(loaded / 1e6).toFixed(0)}／${(total / 1e6).toFixed(0)} MB，只需一次，之後不用網路`);
}

function startWorker(model, lite) {
  worker?.terminate();
  worker = new Worker('worker.js', { type: 'module' });
  return new Promise((ok, bad) => {
    worker.onerror = (e) => bad(new Error(e.message || '引擎無法啟動'));
    worker.onmessage = ({ data }) => {
      if (data.type === 'progress') progress('辨識模型', data.loaded, data.total);
      else if (data.type === 'ready') ok();
      else if (data.type === 'error' && data.stage === 'load') bad(new Error(data.message));
      else if (waiting.has(data.id)) {
        const [y, n] = waiting.get(data.id);
        waiting.delete(data.id);
        data.type === 'error' ? n(new Error(data.message)) : y(data);
      }
    };
    say('載入模型…');
    worker.postMessage({ type: 'load', model, lite, base: new URL('./', location.href).href });
  });
}

async function startLLM() {
  const url = (p) => new URL(p, location.href).href;
  const w = new Wllama({ default: url('llm/main.wasm') }, { allowOffline: true, suppressNativeLog: true });
  w.setCompat({ wasm: url('llm/compat.wasm') });
  const opt = {
    n_ctx: 1024, n_parallel: 1, n_gpu_layers: 0,
    n_threads: self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 2) : 1,
  };
  const progressCallback = ({ loaded, total }) => {
    if (loaded < total) progress('翻譯模型', loaded, total); else { $('progress').hidden = true; say('載入翻譯模型…'); }
  };
  try { await w.loadModelFromUrl(LLM, { ...opt, progressCallback }); }
  catch (e) {
    if (!/quota|space/i.test(String(e?.name) + e?.message)) throw e;
    // 瀏覽器不給存這麼大的檔案：這次先放在記憶體
    const r = await fetch(LLM), total = +r.headers.get('content-length'), parts = [];
    let loaded = 0;
    for (const rd = r.body.getReader(); ;) {
      const { done, value } = await rd.read();
      if (done) break;
      parts.push(new Blob([value])); loaded += value.length;
      progressCallback({ loaded, total });
    }
    await w.loadModel([new Blob(parts)], opt);
  }
  llm = w;
}

async function translate(text, before) {
  const ask = async (prompt) => {
    const r = await llm.createChatCompletion({ messages: [{ role: 'user', content: prompt }], temperature: 0, max_tokens: 160 });
    return r.choices[0].message.content.trim().replace(/\s*\n+\s*/g, ' ');
  };
  let out = before ? await ask(`${before}\n参考上面的信息，把下面的文本翻译成繁体中文，注意不需要翻译上文，也不要额外解释：\n${text}`) : '';
  if (!out || out.length > 3 * text.length + 40) out = await ask(`将以下文本翻译为繁体中文，注意只需要输出翻译后的结果，不要额外解释：\n\n${text}`);
  return toTW(out) || text;
}

// 辨識一段聲音，每翻好一句就交出去
async function process(audio, before, onCue, alive) {
  const r = await new Promise((ok, bad) => {
    const id = ++seq;
    waiting.set(id, [ok, bad]);
    worker.postMessage({ type: 'run', id, audio, lang: $('lang').value || null }, [audio.buffer]);
  });
  for (const c of r.cues) {
    if (!alive()) return;
    c.text ??= await translate(c.src, before);
    if (!alive()) return;
    before = c.src;
    onCue(c);
  }
  if (untested && r.cues.length) { untested = false; store.set('loading', ''); }
}

function say(t, bad = false) { $('status').textContent = t; $('status').classList.toggle('bad', bad); }
const rms = (a, i = 0, j = a.length) => { let s = 0; for (let k = i; k < j; k++) s += a[k] * a[k]; return Math.sqrt(s / Math.max(1, j - i)); };

async function resample(x, rate) {
  if (rate === SR) return x;
  const ctx = new OfflineAudioContext(1, Math.max(1, Math.round(x.length * SR / rate)), SR);
  const b = ctx.createBuffer(1, x.length, rate);
  b.copyToChannel(x, 0);
  const s = ctx.createBufferSource();
  s.buffer = b; s.connect(ctx.destination); s.start();
  return (await ctx.startRendering()).getChannelData(0).slice();
}

// ---------- 影片檔 ----------
const video = $('video');
let job = 0, cues = [], covered = [], holding = false, readAudio = null, duration = 0, lastName = '字幕';

async function openAudio(file) {
  const mix = (buf, into, at) => {
    const n = buf.numberOfChannels;
    for (let c = 0; c < n; c++) {
      const d = buf.getChannelData(c);
      for (let i = 0; i < d.length; i++) { const k = at + i; if (k >= 0 && k < into.length) into[k] += d[i] / n; }
    }
  };
  try {
    const input = new Input({ source: new BlobSource(file), formats: ALL_FORMATS });
    const track = await input.getPrimaryAudioTrack();
    if (!track) throw new Error('NOAUDIO');
    if (!(await track.canDecode())) throw new Error('codec');
    const sink = new AudioBufferSink(track);
    return {
      dur: await track.computeDuration(),
      async read(a, b) {
        let x, rate;
        for await (const { buffer, timestamp } of sink.buffers(a, b)) {
          rate ??= buffer.sampleRate;
          x ??= new Float32Array(Math.ceil((b - a) * rate));
          mix(buffer, x, Math.round((timestamp - a) * rate));
        }
        return x ? resample(x, rate) : new Float32Array(0);
      },
    };
  } catch (e) {
    if (e.message === 'NOAUDIO') throw new Error('這支影片沒有聲音');
    if (file.size > 350e6) throw new Error('這支影片的聲音格式無法讀取，請轉成 MP4（AAC）再試');
    const ctx = new OfflineAudioContext(1, 1, SR);
    let buf;
    try { buf = await ctx.decodeAudioData(await file.arrayBuffer()); }
    catch { throw new Error('讀不到這支影片的聲音，請轉成 MP4（AAC）再試'); }
    const all = new Float32Array(buf.length);
    mix(buf, all, 0);
    return { dur: buf.duration, read: async (a, b) => all.slice(Math.floor(a * SR), Math.floor(b * SR)) };
  }
}

function nextGap(from) {
  let t = from;
  for (const [a, b] of covered) if (a <= t + 0.05 && b > t) t = b;
  if (t < duration - 0.3) return t;
  if (from <= 0) return null;
  t = 0;
  for (const [a, b] of covered) if (a <= t + 0.05 && b > t) t = b;
  return t < duration - 0.3 ? t : null;
}
const isCovered = (t) => t >= duration - 0.3 || covered.some(([a, b]) => a <= t + 0.05 && b > t + 0.05);
function cover(a, b) {
  covered.push([a, b]);
  covered.sort((x, y) => x[0] - y[0]);
  covered = covered.reduce((o, c) => {
    const l = o.at(-1);
    if (l && c[0] <= l[1] + 0.05) l[1] = Math.max(l[1], c[1]); else o.push([...c]);
    return o;
  }, []);
}

async function openFile(file) {
  stopLive();
  const me = ++job;
  show('player');
  cues = []; covered = []; holding = false; readAudio = null; duration = 0;
  $('cue').replaceChildren(); $('srt').disabled = true;
  lastName = file.name.replace(/\.[^.]+$/, '') || '字幕';
  if (video.src) URL.revokeObjectURL(video.src);
  video.src = URL.createObjectURL(file);
  video.load();
  try {
    const src = await openAudio(file);
    if (me !== job) return;
    duration = src.dur; readAudio = src.read;
    await ensureEngine();
    if (me !== job) return;
    worker.postMessage({ type: 'reset' });
    await pump(me);
  } catch (e) { if (me === job) { release(); say(e.message, true); } }
}

async function pump(me) {
  while (me === job) {
    const from = nextGap(Math.max(0, video.currentTime));
    if (from === null) break;
    const first = covered.length === 0;
    let len = Math.min(first ? 12 : 25, duration - from);
    let x = await readAudio(from, from + len);
    if (me !== job) return;
    if (from + len < duration - 0.5 && x.length > 6 * SR) {
      // 在最後 4 秒中最安靜處切開，避免把一個字切成兩半
      const w = SR / 5;
      let best = x.length, low = Infinity;
      for (let i = x.length - 4 * SR; i < x.length - w; i += w / 2) { const r = rms(x, i, i + w); if (r < low) { low = r; best = i + w / 2; } }
      x = x.slice(0, best); len = best / SR;
    }
    if (!holding) say(`翻譯中 ${clock(from)}／${clock(duration)}`);
    if (rms(x) > 0.002) {
      const prev = cues.findLast((c) => c.end <= from + 0.5 && c.end > from - 10)?.src;
      await process(x, prev, (c) => {
        cues.push({ ...c, start: c.start + from, end: c.end + from });
        cues.sort((a, b) => a.start - b.start);
        $('srt').disabled = false;
        cover(from, from + Math.min(c.end, len));
        if (holding && isCovered(video.currentTime + 1)) release(true);
      }, () => me === job);
      if (me !== job) return;
    }
    cover(from, from + len);
    if (holding && isCovered(video.currentTime)) release(true);
  }
  if (me === job) { say(`字幕完成，共 ${cues.length} 句`); release(true); }
}

function release(play) {
  if (!holding) return;
  holding = false;
  $('hold').hidden = true;
  if (play) video.play().catch(() => {});
}

video.addEventListener('playing', guard);
video.addEventListener('timeupdate', guard);
video.addEventListener('error', () => { if (video.src) say('這個瀏覽器無法播放此影片格式，請轉成 MP4', true); });
function guard() {
  if (!video.paused && duration && !isCovered(video.currentTime)) {
    holding = true;
    video.pause();
    $('hold').hidden = false;
  }
}
$('hold').onclick = () => { covered.push([video.currentTime, video.currentTime + 5]); release(true); };

let shown = null;
(function draw() {
  const t = video.currentTime;
  const c = $('player').hidden ? null : cues.findLast((c) => c.start <= t && t < c.end + 0.3) ?? null;
  if (c !== shown) { shown = c; paint($('cue'), c); }
  requestAnimationFrame(draw);
})();

function paint(box, c) {
  box.replaceChildren();
  if (!c) return;
  const a = document.createElement('p'); a.textContent = c.text; a.className = 'zh'; box.append(a);
  if ($('orig').checked && c.src !== c.text) { const b = document.createElement('p'); b.textContent = c.src; b.className = 'src'; box.append(b); }
}
const clock = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;

$('full').onclick = () => {
  const on = document.body.classList.toggle('cinema');
  $('full').textContent = on ? '離開全螢幕' : '全螢幕';
  if (on) $('player').requestFullscreen?.().catch(() => {}); else if (document.fullscreenElement) document.exitFullscreen();
};
document.addEventListener('fullscreenchange', () => {
  if (!document.fullscreenElement) { document.body.classList.remove('cinema'); $('full').textContent = '全螢幕'; }
});

$('srt').onclick = async () => {
  const ts = (t) => { const m = Math.round(t * 1000), p = (n, l = 2) => String(n).padStart(l, '0'); return `${p(Math.floor(m / 36e5))}:${p(Math.floor(m / 6e4) % 60)}:${p(Math.floor(m / 1e3) % 60)},${p(m % 1000, 3)}`; };
  const text = '\ufeff' + cues.map((c, i) => `${i + 1}\n${ts(c.start)} --> ${ts(c.end)}\n${c.text}\n`).join('\n');
  const f = new File([text], `${lastName}.srt`, { type: 'text/plain' });
  if (mobile && navigator.canShare?.({ files: [f] })) return navigator.share({ files: [f] }).catch(() => {});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(f); a.download = f.name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
};

// ---------- 即時收音 ----------
let live = null;
async function startLive(kind) {
  ++job; video.pause(); stopLive();
  show('live');
  $('lines').replaceChildren();
  const s = live = { queue: [], busy: false, buf: [], n: 0, floor: 0.004, voice: false, quiet: 0, speech: 0 };
  try {
    // 要在點擊當下就建立，iPhone 才允許收音
    s.ctx = new AudioContext();
    const media = kind === 'mic'
      ? navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: true } })
      : navigator.mediaDevices.getDisplayMedia({ video: true, audio: { suppressLocalAudioPlayback: false }, systemAudio: 'include' });
    s.stream = await media;
    if (live !== s) return s.stream.getTracks().forEach((t) => t.stop());
    if (!s.stream.getAudioTracks().length) throw new Error('沒有分享到聲音，請重新選擇並勾選「同時分享音訊」');
    await ensureEngine();
    if (live !== s) return;
    worker.postMessage({ type: 'reset' });
    await s.ctx.audioWorklet.addModule('mic-worklet.js');
    await s.ctx.resume();
    const tap = new AudioWorkletNode(s.ctx, 'tap', { outputChannelCount: [1] });
    tap.connect(s.ctx.destination); // 輸出是靜音，接上才會被持續處理
    s.ctx.createMediaStreamSource(new MediaStream(s.stream.getAudioTracks())).connect(tap);
    tap.port.onmessage = ({ data }) => hear(s, data);
    s.stream.getAudioTracks()[0].onended = () => { if (live === s) { stopLive(); say('收音已停止'); } };
    s.lock = await navigator.wakeLock?.request('screen').catch(() => null);
    say(kind === 'mic' ? '正在聽，把手機靠近喇叭' : '正在聽分享的聲音');
  } catch (e) {
    if (live !== s) return;
    stopLive();
    say(e.name === 'NotAllowedError' ? '沒有取得收音權限，請在瀏覽器設定允許後再試' : e.message, true);
  }
}

function hear(s, frame) {
  if (live !== s) return;
  const dt = frame.length / s.ctx.sampleRate, r = rms(frame);
  s.floor = r < s.floor ? r * 0.3 + s.floor * 0.7 : Math.min(0.02, s.floor * (1 + 0.03 * dt * 10));
  const loud = r > Math.max(0.003, s.floor * 2.2);
  $('level').style.transform = `scaleX(${Math.min(1, r * 8)})`;
  s.buf.push(frame); s.n += dt;
  if (loud) { s.speech += dt; s.quiet = 0; } else s.quiet += dt;
  if (!s.speech) { while (s.n > 0.4) { s.buf.shift(); s.n -= dt; } return; }
  if ((s.quiet > 0.45 && s.n > 1.8) || s.quiet > 0.9 || s.n > 7) {
    const parts = s.buf, good = s.speech > 0.35;
    s.buf = []; s.n = 0; s.speech = 0; s.quiet = 0;
    if (!good) return;
    const x = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
    let o = 0; for (const p of parts) { x.set(p, o); o += p.length; }
    s.queue.push(x);
    if (s.queue.length > 2) s.queue.shift(); // 跟不上就捨棄最舊的，保持即時
    drain(s);
  }
}

async function drain(s) {
  if (s.busy) return;
  s.busy = true;
  while (live === s && s.queue.length) {
    try {
      await process(await resample(s.queue.shift(), s.ctx.sampleRate), s.last, (c) => {
        s.last = c.src;
        const li = document.createElement('li');
        paint(li, c);
        $('lines').append(li);
        while ($('lines').children.length > 60) $('lines').firstChild.remove();
        li.scrollIntoView({ block: 'end', behavior: 'smooth' });
      }, () => live === s);
    } catch (e) { say(e.message, true); }
  }
  s.busy = false;
}

function stopLive() {
  const s = live;
  live = null;
  s?.stream?.getTracks().forEach((t) => t.stop());
  s?.ctx?.close().catch(() => {});
  s?.lock?.release?.();
}

// ---------- 畫面 ----------
function show(v) {
  for (const k of ['home', 'player', 'live']) $(k).hidden = k !== v;
  $('back').hidden = v === 'home';
}
$('file').onchange = (e) => { const f = e.target.files[0]; e.target.value = ''; if (f) openFile(f); };
$('mic').onclick = () => startLive('mic');
$('tab').onclick = () => startLive('tab');
$('back').onclick = () => { ++job; stopLive(); video.pause(); release(); document.body.classList.remove('cinema'); show('home'); say(''); };
if (!mobile && navigator.mediaDevices?.getDisplayMedia) $('tab').hidden = false;
$('winlink').hidden = mobile;
$('droidlink').hidden = !/Android/.test(navigator.userAgent);

const crashed = store.get('loading', '');
if (crashed) {
  store.set('loading', '');
  if (crashed === 'llm') { store.set('mt', 'lite'); say('上次記憶體不足，已改用輕巧翻譯。想再試可在下方改回自然'); }
  else if (crashed !== 'tiny') { store.set('model', crashed === 'small' ? 'base' : 'tiny'); say('上次記憶體不足，已改用較小的辨識模型'); }
}
for (const [id, d] of [['lang', ''], ['model', 'base'], ['mt', 'full'], ['fs', '24']]) {
  $(id).value = store.get(id, d);
  $(id).addEventListener('input', () => { store.set(id, $(id).value); size(); });
}
$('orig').checked = store.get('orig', '0') === '1';
$('orig').onchange = () => { store.set('orig', $('orig').checked ? '1' : '0'); shown = undefined; };
function size() { document.documentElement.style.setProperty('--fs', $('fs').value + 'px'); }
size();

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('sw.js').then(() => navigator.serviceWorker.ready).then(() => {
    // 重新載入一次才能啟用多執行緒加速
    if (!self.crossOriginIsolated && !sessionStorage.getItem('iso') && $('home').hidden === false && !loading) {
      sessionStorage.setItem('iso', '1');
      setTimeout(() => location.reload(), 150);
    }
  }).catch(() => {});
}
