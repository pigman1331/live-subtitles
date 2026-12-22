package tw.pigman.subs

import android.content.Context
import android.icu.text.Transliterator
import com.k2fsa.sherpa.onnx.*
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.LinkedBlockingQueue
import kotlin.concurrent.thread

const val RATE = 16000
val LANGS = listOf("" to "自動判斷（中英日韓粵）", "en" to "英文", "ja" to "日文", "ko" to "韓文", "zh" to "中文", "fr" to "法文",
    "de" to "德文", "es" to "西班牙文", "th" to "泰文", "vi" to "越南文", "it" to "義大利文", "pt" to "葡萄牙文", "ru" to "俄文", "id" to "印尼文")

/** SenseVoice 只懂中英日韓粵，但快很多；其他語言用 Whisper。 */
fun usesWhisper(lang: String) = lang !in setOf("", "en", "ja", "ko", "zh", "yue")

class Models(ctx: Context, lang: String) {
    private val dir = File(ctx.getExternalFilesDir(null) ?: ctx.filesDir, "models").apply { mkdirs() }
    private val whisper = usesWhisper(lang)
    val mt = File(dir, "Hy-MT2-1.8B-Q4_K_M.gguf")
    fun f(n: String) = File(dir, n)
    private val list = buildList {
        if (whisper) listOf("base-encoder.int8.onnx", "base-decoder.int8.onnx", "base-tokens.txt").forEach {
            add(it to "csukuangfj/sherpa-onnx-whisper-base/resolve/main/$it") }
        else {
            val r = "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main"
            add("sense.int8.onnx" to "$r/model.int8.onnx"); add("sense-tokens.txt" to "$r/tokens.txt")
        }
        add(mt.name to "tencent/Hy-MT2-1.8B-GGUF/resolve/main/${mt.name}")
    }
    val missing get() = list.filter { !f(it.first).exists() }

    /** 中斷後再按開始會從斷點續傳。 */
    fun download(onProgress: (String) -> Unit) {
        for ((name, path) in missing) {
            val part = f("$name.part")
            var tries = 0
            while (true) {
                try { fetch("https://huggingface.co/$path", part) { a, b ->
                    onProgress("下載模型 ${a / 1000000}／${b / 1000000} MB\n只需一次，之後不用網路") }; break }
                catch (e: IOException) { if (++tries > 5) throw IOException("下載中斷，請確認網路後再按一次（會接續下載）", e); Thread.sleep(2000L * tries) }
            }
            if (!part.renameTo(f(name))) throw IOException("無法儲存模型，請確認手機空間")
        }
    }

    private fun fetch(url: String, out: File, onProgress: (Long, Long) -> Unit) {
        var have = out.length()
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = 20000; c.readTimeout = 30000
        if (have > 0) c.setRequestProperty("Range", "bytes=$have-")
        try {
            when (c.responseCode) {
                206 -> {}
                200 -> have = 0
                416 -> return           // 已經抓完
                else -> throw IOException("伺服器回應 ${c.responseCode}")
            }
            val total = have + c.contentLengthLong
            c.inputStream.use { i -> FileOutputStream(out, have > 0).use { o ->
                val b = ByteArray(1 shl 16); var last = 0L
                while (true) {
                    val n = i.read(b); if (n < 0) break
                    o.write(b, 0, n); have += n
                    if (System.currentTimeMillis() - last > 300) { last = System.currentTimeMillis(); onProgress(have, total) }
                }
            } }
            if (have != total) throw IOException("檔案不完整")
        } finally { c.disconnect() }
    }
}

object Zh {
    private val t = Transliterator.getInstance("Simplified-Traditional")
    // 這些字在繁體裡本來就存在，單獨轉換會改錯（皇后、公里、茶几…）
    private const val KEEP = "后里台只余云干斗谷几丑采范伙姜杰借卷据克困累漆曲舍胜松涂万咸旋郁岳扎折征志致制钟周朱准系仆朴复冲表布板别丰么沈吃凶术叶面占同回向和合局家才升群秋游注托念广厂儿了尽当发干划价体适"
    fun full(s: String): String = t.transliterate(s)
    /** 模型輸出已是繁體，只修正偶爾漏掉的簡體字。 */
    fun fix(s: String) = buildString { for (c in s) {
        if (c in KEEP) append(c) else { val r = t.transliterate(c.toString()); append(if (r.length == 1) r[0] else c) } } }
}

class Mt(path: String, threads: Int) {
    private var h = load(path, threads).also { require(it != 0L) { "翻譯模型載入失敗（記憶體可能不足）" } }
    private external fun load(path: String, threads: Int): Long
    private external fun run(h: Long, prompt: ByteArray, max: Int): ByteArray
    private external fun free(h: Long)

    private fun ask(q: String) = String(run(h, "<｜hy_begin▁of▁sentence｜><｜hy_User｜>$q<｜hy_Assistant｜>".toByteArray(), 160))
        .trim().replace(Regex("\\s*\\n+\\s*"), " ")

    fun translate(text: String, before: String): String {
        var out = if (before.isEmpty()) "" else
            ask("$before\n参考上面的信息，把下面的文本翻译成繁体中文，注意不需要翻译上文，也不要额外解释：\n$text")
        if (out.isEmpty() || out.length > 3 * text.length + 40)
            out = ask("将以下文本翻译为繁体中文，注意只需要输出翻译后的结果，不要额外解释：\n\n$text")
        return Zh.fix(out).ifEmpty { text }
    }
    fun close() { if (h != 0L) free(h); h = 0 }
    companion object { init { System.loadLibrary("subs") } }
}

class Line(val src: String, val text: String, val delayMs: Long)

/** 聲音進來 → 斷句 → 辨識 → 翻譯 → onLine。feed 可從任何單一執行緒呼叫。 */
class Pipeline(ctx: Context, private val lang: String, private val realtime: Boolean, private val onLine: (Line) -> Unit) {
    private val m = Models(ctx, lang)
    private val cores = Runtime.getRuntime().availableProcessors()
    private val vad = Vad(ctx.assets, VadModelConfig(SileroVadModelConfig("silero_vad.onnx", 0.4f, 0.35f, 0.25f, 512, 7f)))
    private val asr = OfflineRecognizer(null, OfflineRecognizerConfig(modelConfig = OfflineModelConfig(numThreads = minOf(4, cores)).apply {
        if (usesWhisper(lang)) {
            whisper = OfflineWhisperModelConfig(m.f("base-encoder.int8.onnx").path, m.f("base-decoder.int8.onnx").path, lang, "transcribe", 300)
            tokens = m.f("base-tokens.txt").path; modelType = "whisper"
        } else {
            senseVoice = OfflineSenseVoiceModelConfig(m.f("sense.int8.onnx").path, lang.ifEmpty { "auto" }, true)
            tokens = m.f("sense-tokens.txt").path
        }
    }))
    private val mt = Mt(m.mt.path, minOf(4, maxOf(2, cores / 2)))
    private class Seg(val pcm: FloatArray, val at: Long)
    private val q = LinkedBlockingQueue<Seg>()
    private val stop = Seg(FloatArray(0), 0)
    private var rest = FloatArray(0)
    private val worker = thread(name = "translate") { loop() }

    fun feed(x: FloatArray) {
        val all = rest + x
        var i = 0
        while (i + 512 <= all.size) { vad.acceptWaveform(all.copyOfRange(i, i + 512)); i += 512 }
        rest = all.copyOfRange(i, all.size)
        drain()
    }
    private fun drain() {
        while (!vad.empty()) {
            q.put(Seg(vad.front().samples, System.currentTimeMillis())); vad.pop()
            while (realtime && q.size > 2) q.poll()   // 跟不上就捨棄最舊的，保持即時
        }
    }

    private fun loop() {
        val prev = ArrayDeque<Pair<Long, String>>()
        while (true) {
            val s = q.take()
            if (s === stop) break
            try {
                val st = asr.createStream()
                st.acceptWaveform(s.pcm, RATE)
                asr.decode(st)
                val r = asr.getResult(st)
                st.release()
                val text = r.text.trim()
                if (text.count { it.isLetterOrDigit() } < 1) continue
                val from = if (lang.isEmpty()) r.lang else lang
                while (prev.isNotEmpty() && (prev.size > 2 || s.at - prev.first().first > 15000)) prev.removeFirst()
                val out = if ("zh" in from || "yue" in from) Zh.full(text) else mt.translate(text, prev.joinToString(" ") { it.second })
                prev.addLast(s.at to text)
                onLine(Line(text, out, System.currentTimeMillis() - s.at))
            } catch (e: Exception) { android.util.Log.e("SUBS", "segment", e) }
        }
    }

    /** 做完手上的句子後釋放記憶體。會等待，不要在主執行緒呼叫。 */
    fun close() {
        vad.flush(); drain()
        q.put(stop); worker.join()
        mt.close(); asr.release(); vad.release()
    }
}
