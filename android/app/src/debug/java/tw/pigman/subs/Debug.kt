package tw.pigman.subs

import android.content.Intent
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.util.Log
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.concurrent.thread

/** 自動測試入口，正式版不含這段。 */
object Debug {
    private var keep: MediaPlayer? = null   // 避免播放器被回收而中斷
    fun hook(a: MainActivity, i: Intent) {
        val dir = a.getExternalFilesDir(null)!!
        when (i.getStringExtra("test")) {
            "file" -> thread {
                try {
                    val m = Models(a, ""); m.download { }
                    Log.i("SUBS", "DOWNLOADED")
                    val t = System.currentTimeMillis()
                    val p = Pipeline(a, "", false) { Log.i("SUBS", "FILE ${it.delayMs}ms | ${it.src} | ${it.text}") }
                    Log.i("SUBS", "LOADED ${System.currentTimeMillis() - t}ms")
                    for (n in listOf("jfk.raw", "ja.raw")) {
                        val b = ByteBuffer.wrap(File(dir, n).readBytes()).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
                        p.feed(FloatArray(b.remaining()) { k -> b.get(k) / 32768f } + FloatArray(RATE))
                    }
                    p.close()
                    Models(a, "fr").download { }
                    val w = Pipeline(a, "fr", false) { Log.i("SUBS", "FILEFR ${it.delayMs}ms | ${it.src} | ${it.text}") }
                    val b = ByteBuffer.wrap(File(dir, "fr.raw").readBytes()).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
                    w.feed(FloatArray(b.remaining()) { k -> b.get(k) / 32768f } + FloatArray(RATE))
                    w.close()
                    Log.i("SUBS", "FILEDONE")
                } catch (e: Throwable) { Log.e("SUBS", "FILEFAIL", e) }
            }
            "live" -> {
                a.window.decorView.postDelayed({ a.toggle() }, 1000)
                thread {
                    while (!CaptionService.status.startsWith("執行中")) Thread.sleep(300)
                    Log.i("SUBS", "PLAYING")
                    val mp = MediaPlayer(); keep = mp
                    mp.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
                    mp.setDataSource(File(dir, "ted.wav").path); mp.prepare(); mp.start()
                }
            }
        }
    }
}
