"""離線字幕引擎：系統聲音 → 斷句 → 語音辨識 → 翻譯。不含任何介面。"""
import atexit, ctypes, os, queue, re, secrets, socket, subprocess, sys, threading, time
from pathlib import Path

import numpy as np
import requests

SR = 16000
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LiveSubtitles"
MODEL_DIR = DATA_DIR / "models"

ASR_MODELS = {
    "base": ("Systran/faster-whisper-base", "快速（舊電腦）"),
    "small": ("Systran/faster-whisper-small", "標準（建議）"),
    "turbo": ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "精準（需較新 CPU，下載 1.6 GB）"),
}
MT_REPO = "tencent/Hy-MT2-1.8B-GGUF"
TARGETS = {
    "zh": ("繁體中文", "繁体中文"),
    "en": ("English", "英语"),
    "ja": ("日本語", "日语"),
    "ko": ("한국어", "韩语"),
}


# ---------- 模型下載 ----------
def _hf_files(repo, want):
    r = requests.get(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true", timeout=30)
    r.raise_for_status()
    return [(f["path"], f["size"]) for f in r.json() if f["type"] == "file" and want(f["path"])]


def fetch_model(repo, want, progress):
    """下載一次後永久離線使用；中斷可續傳。回傳資料夾。"""
    folder = MODEL_DIR / repo.replace("/", "--")
    done = folder / ".complete"
    if done.exists():
        return folder
    folder.mkdir(parents=True, exist_ok=True)
    files = _hf_files(repo, want)
    if not files:
        raise RuntimeError(f"找不到模型檔：{repo}")
    total = sum(s for _, s in files)
    got = 0
    for path, size in files:
        out = folder / path
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists() and out.stat().st_size == size:
            got += size
            continue
        part = out.with_name(out.name + ".part")
        for attempt in range(6):
            have = part.stat().st_size if part.exists() else 0
            if have > size:
                part.unlink()
                have = 0
            if have == size:
                break
            try:
                head = {"Range": f"bytes={have}-"} if have else {}
                with requests.get(f"https://huggingface.co/{repo}/resolve/main/{path}",
                                  headers=head, stream=True, timeout=30) as r:
                    r.raise_for_status()
                    if have and r.status_code != 206:
                        have = 0
                    with open(part, "ab" if have else "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                            have += len(chunk)
                            progress(got + have, total)
            except requests.RequestException:
                time.sleep(2 * (attempt + 1))
        if not part.exists() or part.stat().st_size != size:
            raise RuntimeError("模型下載中斷，請檢查網路後再按一次開始（會從中斷處續傳）")
        part.replace(out)
        got += size
    done.touch()
    return folder


# ---------- 斷句 ----------
class Segmenter:
    """用 Silero VAD 找人聲，在停頓處切句；一直沒停頓就在最安靜處切。"""

    def __init__(self, emit, max_len=6.0):
        from faster_whisper.vad import get_speech_timestamps, VadOptions
        self._vad = lambda a: get_speech_timestamps(a, VadOptions(
            threshold=0.45, min_silence_duration_ms=250, speech_pad_ms=120, min_speech_duration_ms=150))
        self.emit, self.max_len = emit, max_len
        self.buf = np.zeros(0, np.float32)
        self.pos = 0          # buf[0] 的絕對取樣位置
        self.pending = 0

    def _drop(self, n):
        self.buf = self.buf[n:]
        self.pos += n

    def _out(self, a, b):
        self.emit(self.buf[a:b].copy(), (self.pos + a) / SR, (self.pos + b) / SR)

    def feed(self, pcm):
        self.buf = np.concatenate([self.buf, pcm])
        self.pending += len(pcm)
        if self.pending < 0.3 * SR:
            return
        self.pending = 0
        ts = self._vad(self.buf)
        if not ts:
            if len(self.buf) > SR:
                self._drop(len(self.buf) - SR // 2)
            return
        s, e = ts[0]["start"], min(ts[-1]["end"], len(self.buf))
        tail = (len(self.buf) - e) / SR
        need = 0.4 if e - s > 1.5 * SR else 0.8
        if tail >= need:
            self._out(s, e)
            self._drop(e)
        elif len(self.buf) - s >= self.max_len * SR:
            n = len(self.buf)
            w = SR // 10
            cand = range(n - 2 * SR, n - w, w // 2)
            cut = min(cand, key=lambda i: float(np.dot(self.buf[i:i + w], self.buf[i:i + w]))) + w // 2
            self._out(s, cut)
            self._drop(cut)

    def flush(self):
        ts = self._vad(self.buf) if len(self.buf) > SR // 5 else []
        if ts:
            self._out(ts[0]["start"], len(self.buf))
        self._drop(len(self.buf))


# ---------- 語音辨識 ----------
# Whisper 在音樂或雜訊上常憑空生出的句子
_GHOST = re.compile(
    r"(thanks? (you )?for watching|subscribe to|subtitles? by|amara\.org|ご視聴ありがとう|チャンネル登録|"
    r"시청해 ?주셔서 감사|字幕[由by製提]|請不吝|请不吝|点赞|點贊|明鏡與點點|明镜与点点|MBC 뉴스)", re.I)


class Recognizer:
    def __init__(self, folder):
        import faster_whisper.transcribe as ft
        from faster_whisper import WhisperModel
        from faster_whisper.audio import pad_or_trim
        # Whisper 預設把每句補到 30 秒才算；句子最長 6 秒，補到 10 秒即可，實測快 3 倍以上且文字相同
        ft.pad_or_trim = lambda x, length=3000, *, axis=-1: pad_or_trim(x, 1000, axis=axis)
        threads = max(2, min(8, (os.cpu_count() or 4) // 2))
        self.model = WhisperModel(str(folder), device="cpu", compute_type="int8", cpu_threads=threads)
        self.last = None

    def __call__(self, audio, lang=None):
        def run(l):
            return self.model.transcribe(audio, language=l, beam_size=1, condition_on_previous_text=False,
                                         without_timestamps=True, temperature=[0.0, 0.4])
        segs, info = run(lang)
        if not lang:
            # 短句的語言判斷不穩：沒把握時沿用上一句的語言
            if info.language_probability < 0.7 and self.last and info.language != self.last:
                segs, info = run(self.last)
            elif info.language_probability >= 0.7:
                self.last = info.language
        out = []
        for s in segs:
            if s.no_speech_prob > 0.6 and s.avg_logprob < -0.8:
                continue
            if s.compression_ratio > 2.4 or s.avg_logprob < -1.5:
                continue
            out.append(s.text.strip())
        text = " ".join(out).strip()
        if len(text) < 60 and _GHOST.search(text):
            text = ""
        if not re.search(r"\w", text):
            text = ""
        return text, info.language


# ---------- 翻譯 ----------
def _job_object():
    """主程式不管怎麼結束，翻譯子程式都會一起關閉。"""
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", w.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

    class Ext(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job = k.CreateJobObjectW(None, None)
    ext = Ext()
    ext.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, ctypes.byref(ext), ctypes.sizeof(ext))
    return k, job


class Translator:
    def __init__(self, gguf, gpu=True, log=print):
        from opencc import OpenCC
        self.cc = OpenCC("s2twp")
        self.gguf, self.proc, self.log = gguf, None, log
        self.http = requests.Session()
        self.http.trust_env = False  # 本機連線不走公司代理
        atexit.register(self.close)
        for ngl in ([99, 0] if gpu else [0]):
            try:
                self._start(ngl)
                self._raw("Good morning.", "zh", 60)   # 暖機
                t = time.time()
                out = self._raw("Hello, how are you today?", "zh", 60)
                cost = time.time() - t
                # 有些內顯驅動會輸出亂碼或比 CPU 還慢，測過才用
                if re.search(r"[你您]", out) and (ngl == 0 or cost < 2.0):
                    self.mode = "GPU" if ngl else "CPU"
                    self.log(f"翻譯引擎：{self.mode}，{cost:.2f} 秒／句")
                    return
                self.log(f"翻譯引擎 ngl={ngl} 未通過測試：{out!r} {cost:.1f}s")
            except Exception as e:
                self.log(f"翻譯引擎 ngl={ngl} 啟動失敗：{e}")
            self.close()
        raise RuntimeError("翻譯引擎無法啟動，請看記錄檔 " + str(DATA_DIR / "llama.log"))

    def _start(self, ngl):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        # 只有本程式能呼叫翻譯引擎，其他程式或網頁不行
        key = secrets.token_hex(16)
        self.http.headers["Authorization"] = f"Bearer {key}"
        exe = APP_DIR / "llama" / "llama-server.exe"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        threads = max(2, min(8, (os.cpu_count() or 4) // 2))
        with open(DATA_DIR / "llama.log", "wb") as logf:
            self.proc = subprocess.Popen(
                [str(exe), "-m", str(self.gguf), "--host", "127.0.0.1", "--port", str(self.port), "--jinja",
                 "-c", "2048", "-np", "1", "-ngl", str(ngl), "-t", str(threads)],
                stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=str(exe.parent),
                env={**os.environ, "LLAMA_API_KEY": key},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if os.name == "nt":
            self._k, self._job = _job_object()
            self._k.AssignProcessToJobObject(self._job, int(self.proc._handle))
        end = time.time() + 120
        while time.time() < end:
            if self.proc.poll() is not None:
                raise RuntimeError(f"llama-server 結束（{self.proc.returncode}）")
            try:
                if self.http.get(f"http://127.0.0.1:{self.port}/health", timeout=2).status_code == 200:
                    return
            except requests.RequestException:
                pass
            time.sleep(0.3)
        raise RuntimeError("llama-server 逾時")

    def _raw(self, text, target, timeout=20, before=""):
        if before:  # 帶前文，代名詞與多義字才翻得準
            prompt = (f"{before}\n参考上面的信息，把下面的文本翻译成{TARGETS[target][1]}，"
                      f"注意不需要翻译上文，也不要额外解释：\n{text}")
        else:
            prompt = f"将以下文本翻译为{TARGETS[target][1]}，注意只需要输出翻译后的结果，不要额外解释：\n\n{text}"
        r = self.http.post(f"http://127.0.0.1:{self.port}/v1/chat/completions", timeout=timeout, json={
            "messages": [{"role": "user", "content": prompt}], "temperature": 0,
            "repeat_penalty": 1.05, "max_tokens": 200})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()

    def __call__(self, text, src, target, before=""):
        if src in ("zh", "yue") and target == "zh":
            return self.cc.convert(text)
        if src == target:
            return text
        out = re.sub(r"\s*\n+\s*", " ", self._raw(text, target, before=before))
        if before and len(out) > 3 * len(text) + 40:  # 誤把前文也翻進來時，改用單句重翻
            out = re.sub(r"\s*\n+\s*", " ", self._raw(text, target))
        if target == "zh":
            out = self.cc.convert(out)
        return out or text

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(5)
        self.proc = None


# ---------- 抓系統正在播放的聲音 ----------
class Loopback:
    """錄下預設喇叭/耳機正在播的聲音；換輸出裝置（例如接上藍牙耳機）會自動跟著換。"""

    def __init__(self, sink, on_device=lambda n: None):
        self.sink, self.on_device = sink, on_device
        self.stop_ev = threading.Event()
        self.error = None
        self.level = self.peak = 0.0
        self.frames = 0      # 診斷用
        self.errors = []
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_ev.set()
        self.thread.join(5)

    @staticmethod
    def _pick(p):
        dev = p.get_default_wasapi_loopback()
        # VB-CABLE 虛擬喇叭錄不到系統聲音，要改從它的另一端 CABLE Output 收
        m = re.search(r"\(VB-Audio[^)]*\)", dev["name"])
        if m:
            for i in range(p.get_device_count()):
                d = p.get_device_info_by_index(i)
                if (d["hostApi"] == dev["hostApi"] and d["maxInputChannels"] and m[0] in d["name"]
                        and not d.get("isLoopbackDevice")):
                    return d
        return dev

    def _run(self):
        import pyaudiowpatch as pa
        import soxr
        name = None
        while not self.stop_ev.is_set():
            p, stream = pa.PyAudio(), None
            q = queue.Queue()
            try:
                dev = self._pick(p)
                rate, ch = int(dev["defaultSampleRate"]), dev["maxInputChannels"]

                def cb(data, frames, info, status):
                    q.put(data)
                    return None, pa.paContinue

                stream = p.open(format=pa.paInt16, channels=ch, rate=rate, input=True,
                                input_device_index=dev["index"], frames_per_buffer=rate // 10, stream_callback=cb)
                rs = soxr.ResampleStream(rate, SR, 1, dtype="float32")
                self.error = None
                if dev["name"] != name:
                    name = dev["name"]
                    self.on_device(name.replace(" [Loopback]", ""))
                quiet = time.time()
                while not self.stop_ev.is_set():
                    try:
                        raw = q.get(timeout=0.25)
                        quiet = time.time()
                        x = np.frombuffer(raw, np.int16).astype(np.float32).reshape(-1, ch) / 32768
                        x = x[:, :2].mean(axis=1) if ch > 1 else x[:, 0]
                        self.level = float(np.abs(x).max()) if len(x) else 0.0
                        y = rs.resample_chunk(x)
                        self.peak = max(self.peak, self.level)
                        self.frames += len(x)
                        if len(y):
                            self.sink(y)
                    except queue.Empty:
                        # 沒有程式在播放時 Windows 不會送資料，補靜音讓最後一句能收尾
                        self.level = 0.0
                        self.sink(np.zeros(SR // 4, np.float32))
                        if time.time() - quiet > 4:
                            break  # 重新開啟，順便檢查預設裝置是否換了
            except Exception as e:
                self.error = str(e)
                self.errors.append(repr(e))
                self.stop_ev.wait(2)
            finally:
                try:
                    if stream:
                        stream.close()
                finally:
                    p.terminate()


# ---------- 組合 ----------
class Pipeline:
    """cb(kind, payload)：status / progress / source / line / error"""

    def __init__(self, cfg, cb):
        self.cfg, self.cb = cfg, cb
        self.asr = self.mt = self.cap = None
        self.asr_name = None
        self.running = False
        self.lines = []

    def load(self):
        def prog(label):
            state = {"t": 0}

            def f(a, b):
                if time.time() - state["t"] > 0.2 or a >= b:
                    state["t"] = time.time()
                    self.cb("progress", (label, a, b))
            return f
        name = self.cfg["model"]
        if self.asr is None or self.asr_name != name:
            self.asr = None
            folder = fetch_model(ASR_MODELS[name][0], lambda p: p.endswith((".bin", ".json", ".txt")),
                                 prog("下載語音辨識模型"))
            self.cb("status", "載入語音辨識…")
            self.asr, self.asr_name = Recognizer(folder), name
        if self.mt is None:
            folder = fetch_model(MT_REPO, lambda p: re.search(r"Q4_K_M\.gguf$", p, re.I), prog("下載翻譯模型"))
            self.cb("status", "載入翻譯引擎…")
            self.mt = Translator(next(folder.rglob("*.gguf")), self.cfg.get("gpu", True),
                                 lambda m: self.cb("log", m))

    def start(self, capture=True):
        self.running = True
        self.q_asr, self.q_mt = queue.Queue(), queue.Queue()
        self.asr.last = None
        self.lines = []
        self.seg = Segmenter(lambda a, s, e: self.q_asr.put((a, s, e, time.time())))
        self.threads = [threading.Thread(target=f, daemon=True) for f in (self._asr_loop, self._mt_loop)]
        for t in self.threads:
            t.start()
        if capture:
            self.cap = Loopback(self.seg.feed, lambda n: self.cb("status", f"正在聽：{n}"))

    def stop(self):
        """停止並等處理中的句子做完。"""
        if not self.running:
            return
        if self.cap:
            self.cap.stop()
            self.cap = None
        self.seg.flush()
        self.q_asr.put(None)
        for t in self.threads:
            t.join(30)
        self.running = False

    def _asr_loop(self):
        while (item := self.q_asr.get()) is not None:
            # 電腦跟不上時丟掉最舊的句子，讓字幕貼近畫面
            while self.cfg.get("realtime", True) and self.q_asr.qsize() >= 2:
                nxt = self.q_asr.get()
                if nxt is None:
                    self.q_asr.put(None)
                    break
                item = nxt
                self.cb("lag", None)
            audio, s, e, t0 = item
            try:
                text, lang = self.asr(audio, self.cfg.get("source") or None)
                if text:
                    self.q_mt.put((text, lang, s, e, t0))
            except Exception as ex:
                self.cb("error", f"辨識錯誤：{ex}")
        self.q_mt.put(None)

    def _mt_loop(self):
        n, prev = 0, []
        while (item := self.q_mt.get()) is not None:
            text, lang, s, e, t0 = item
            prev = [(e0, p) for e0, p in prev if s - e0 < 15][-2:]  # 隔太久就當作換話題
            n += 1
            self.cb("source", (n, text))
            try:
                out = self.mt(text, lang, self.cfg["target"], " ".join(p for _, p in prev))
            except Exception as ex:
                self.cb("error", f"翻譯錯誤：{ex}")
                out = text
            prev.append((e, text))
            line = dict(id=n, start=s, end=e, src=text, lang=lang, text=out, delay=round(time.time() - t0, 2))
            self.lines.append(line)
            self.cb("line", line)

    def close(self):
        self.stop()
        if self.mt:
            self.mt.close()


def to_srt(lines):
    def ts(t):
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    return "\n".join(f"{i}\n{ts(l['start'])} --> {ts(l['end'])}\n{l['text']}\n{l['src']}\n"
                     for i, l in enumerate(lines, 1))
