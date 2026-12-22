package tw.pigman.subs

import android.app.*
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.media.*
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.view.Gravity
import android.view.MotionEvent
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.concurrent.thread

/** 錄下其他 App 正在播的聲音，把翻譯浮在畫面上。 */
class CaptionService : Service() {
    companion object {
        @Volatile var running = false
        @Volatile var status = ""
        var onChange: (() -> Unit)? = null
        const val STOP = "stop"
    }
    private val ui = Handler(Looper.getMainLooper())
    private val prefs by lazy { getSharedPreferences("s", Context.MODE_PRIVATE) }
    private var projection: MediaProjection? = null
    @Volatile private var alive = false
    private var box: LinearLayout? = null
    private lateinit var zh: TextView
    private lateinit var src: TextView
    private lateinit var lp: WindowManager.LayoutParams
    private val hide = Runnable { box?.alpha = 0f }

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(i: Intent?, flags: Int, id: Int): Int {
        if (i == null || i.action == STOP) { stopSelf(); return START_NOT_STICKY }
        if (alive) return START_NOT_STICKY
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("s", "字幕執行中", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, CaptionService::class.java).setAction(STOP), PendingIntent.FLAG_IMMUTABLE)
        startForeground(1, Notification.Builder(this, "s").setSmallIcon(R.drawable.ic_sub).setContentTitle("即時字幕執行中")
            .setContentIntent(open).addAction(Notification.Action.Builder(null, "停止", stop).build()).build(),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        @Suppress("DEPRECATION") val data = i.getParcelableExtra<Intent>("data")
        val p = data?.let { getSystemService(MediaProjectionManager::class.java).getMediaProjection(i.getIntExtra("code", 0), it) }
        if (p == null) { tell("沒有取得擷取權限"); stopSelf(); return START_NOT_STICKY }
        p.registerCallback(object : MediaProjection.Callback() { override fun onStop() { stopSelf() } }, ui)
        projection = p
        alive = true; running = true
        addOverlay()
        show("載入模型中…", "")
        thread(name = "capture") { capture(p) }
        return START_NOT_STICKY
    }

    private fun tell(s: String) { status = s; ui.post { onChange?.invoke() } }

    private fun capture(p: MediaProjection) {
        var pipe: Pipeline? = null
        var rec: AudioRecord? = null
        try {
            pipe = Pipeline(this, prefs.getString("lang", "")!!, true) { l ->
                if (BuildConfig.DEBUG) android.util.Log.i("SUBS", "LIVE ${l.delayMs}ms | ${l.src} | ${l.text}")
                ui.post { show(l.text, l.src) }
            }
            rec = AudioRecord.Builder()
                .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_FLOAT).setSampleRate(RATE)
                    .setChannelMask(AudioFormat.CHANNEL_IN_MONO).build())
                .setBufferSizeInBytes(RATE * 4 * 2)
                .setAudioPlaybackCaptureConfig(AudioPlaybackCaptureConfiguration.Builder(p)
                    .addMatchingUsage(AudioAttributes.USAGE_MEDIA).addMatchingUsage(AudioAttributes.USAGE_GAME)
                    .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN).build())
                .build()
            rec.startRecording()
            tell("執行中，去播放影片吧")
            ui.post { show("字幕已就緒，播放影片吧", "拖曳可移動位置") }
            val b = FloatArray(1600)
            var heard = false; var n = 0
            while (alive) {
                val k = rec.read(b, 0, b.size, AudioRecord.READ_BLOCKING)
                if (k <= 0) { Thread.sleep(50); continue }
                if (!heard) {
                    heard = b.any { it != 0f }
                    if (!heard && ++n == 200) tell("還沒收到聲音。若影片已在播放，代表該 App 禁止擷取聲音（Netflix 等付費影音常見）")
                    if (heard) tell("執行中")
                }
                pipe.feed(if (k == b.size) b.copyOf() else b.copyOf(k))
            }
        } catch (e: Throwable) {
            android.util.Log.e("SUBS", "capture", e)
            tell("無法啟動：${e.message}")
        } finally {
            try { rec?.stop() } catch (_: Exception) {}
            rec?.release()
            pipe?.close()
            ui.post { stopSelf() }
        }
    }

    // ---------- 懸浮字幕 ----------
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun addOverlay() {
        val wm = getSystemService(WindowManager::class.java)
        zh = TextView(this).apply { setTextColor(Color.WHITE); typeface = Typeface.DEFAULT_BOLD; gravity = Gravity.CENTER; setShadowLayer(4f, 0f, 1f, Color.BLACK) }
        src = TextView(this).apply { setTextColor(Color.rgb(255, 216, 77)); gravity = Gravity.CENTER; maxLines = 3; setShadowLayer(4f, 0f, 1f, Color.BLACK) }
        val b = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(8), dp(14), dp(8))
            background = GradientDrawable().apply { setColor(Color.argb(165, 0, 0, 0)); cornerRadius = dp(10).toFloat() }
            addView(zh); addView(src)
        }
        lp = WindowManager.LayoutParams(width(), WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS, PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL; y = startY() }
        var y0 = 0f; var ly = 0
        b.setOnTouchListener { v, e ->
            when (e.action) {
                MotionEvent.ACTION_DOWN -> { y0 = e.rawY; ly = lp.y }
                MotionEvent.ACTION_MOVE -> {
                    lp.y = (ly + (y0 - e.rawY).toInt()).coerceIn(0, resources.displayMetrics.heightPixels - dp(80))
                    wm.updateViewLayout(v, lp)
                }
                MotionEvent.ACTION_UP -> prefs.edit().putFloat(posKey(), lp.y.toFloat() / resources.displayMetrics.heightPixels).apply()
            }
            true
        }
        wm.addView(b, lp)
        box = b
    }
    // 直向與橫向各記一個位置
    private fun posKey() = if (resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE) "yl" else "yp"
    private fun startY() = (prefs.getFloat(posKey(), if (posKey() == "yl") .08f else .16f) * resources.displayMetrics.heightPixels).toInt()
    private fun width() = resources.displayMetrics.run { minOf((widthPixels * .92f).toInt(), dp(760)) }

    override fun onConfigurationChanged(c: Configuration) {
        super.onConfigurationChanged(c)
        box?.let { lp.width = width(); lp.y = startY(); getSystemService(WindowManager::class.java).updateViewLayout(it, lp) }
    }

    private fun show(a: String, b: String) {
        val v = box ?: return
        val size = prefs.getInt("size", 20).toFloat()
        zh.textSize = size; src.textSize = maxOf(12f, size * .62f)
        zh.text = a; src.text = b
        src.visibility = if (b.isNotEmpty() && b != a && prefs.getBoolean("src", true)) TextView.VISIBLE else TextView.GONE
        v.alpha = 1f
        ui.removeCallbacks(hide)
        ui.postDelayed(hide, (a.length * 280L).coerceIn(4000, 10000))
    }

    override fun onDestroy() {
        alive = false; running = false
        ui.removeCallbacks(hide)
        box?.let { getSystemService(WindowManager::class.java).removeView(it) }
        box = null
        projection?.stop(); projection = null
        if (status.startsWith("執行中")) status = "已停止"
        onChange?.invoke()
        super.onDestroy()
    }
}
