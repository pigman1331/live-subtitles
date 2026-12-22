package tw.pigman.subs

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.media.projection.MediaProjectionConfig
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.*
import kotlin.concurrent.thread

class MainActivity : Activity() {
    private val prefs by lazy { getSharedPreferences("s", Context.MODE_PRIVATE) }
    private lateinit var go: Button
    private lateinit var st: TextView
    private var busy = false
    private var wantStart = false
    private val yellow = Color.rgb(255, 216, 77)
    private val panel = Color.rgb(40, 49, 60)
    private val ink = Color.rgb(233, 237, 242)
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun round(c: Int) = GradientDrawable().apply { setColor(c); cornerRadius = dp(12).toFloat() }

    override fun onCreate(s: Bundle?) {
        super.onCreate(s)
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(24), dp(20), dp(24)) }
        col.addView(TextView(this).apply { text = "即時字幕"; textSize = 24f; setTextColor(ink); typeface = Typeface.DEFAULT_BOLD })
        go = Button(this).apply {
            textSize = 20f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.rgb(23, 28, 35)); background = round(yellow); isAllCaps = false
            setOnClickListener { toggle() }
        }
        col.addView(go, LinearLayout.LayoutParams(-1, dp(64)).apply { topMargin = dp(20) })
        st = TextView(this).apply { textSize = 16f; setTextColor(Color.rgb(169, 181, 195)); minLines = 3; setPadding(0, dp(12), 0, dp(8)) }
        col.addView(st)
        val langs = Spinner(this).apply {
            background = round(panel); setPadding(dp(8), dp(6), dp(8), dp(6)); setPopupBackgroundDrawable(round(panel))
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, LANGS.map { it.second })
            setSelection(LANGS.indexOfFirst { it.first == prefs.getString("lang", "") }.coerceAtLeast(0))
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(a: AdapterView<*>?, v: View?, i: Int, id: Long) { prefs.edit().putString("lang", LANGS[i].first).apply() }
                override fun onNothingSelected(a: AdapterView<*>?) {}
            }
        }
        row(col, "影片語言", langs)
        row(col, "字幕大小", SeekBar(this).apply {
            max = 24; progress = prefs.getInt("size", 20) - 14
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(b: SeekBar?, v: Int, u: Boolean) { prefs.edit().putInt("size", v + 14).apply() }
                override fun onStartTrackingTouch(b: SeekBar?) {}
                override fun onStopTrackingTouch(b: SeekBar?) {}
            })
        })
        col.addView(CheckBox(this).apply {
            text = "同時顯示原文"; textSize = 16f; setTextColor(ink); isChecked = prefs.getBoolean("src", true)
            setOnCheckedChangeListener { _, v -> prefs.edit().putBoolean("src", v).apply() }
        }, LinearLayout.LayoutParams(-1, dp(52)))
        setContentView(ScrollView(this).apply {
            addView(col)
            setOnApplyWindowInsetsListener { v, i -> @Suppress("DEPRECATION") v.setPadding(0, i.systemWindowInsetTop, 0, i.systemWindowInsetBottom); i }
        })
        if (BuildConfig.DEBUG) Debug.hook(this, intent)
    }

    private fun row(col: LinearLayout, label: String, v: View) {
        val r = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        r.addView(TextView(this).apply { text = label; textSize = 16f; setTextColor(ink) }, LinearLayout.LayoutParams(dp(88), -2))
        r.addView(v, LinearLayout.LayoutParams(0, -2, 1f))
        col.addView(r, LinearLayout.LayoutParams(-1, dp(56)))
    }

    override fun onResume() {
        super.onResume()
        CaptionService.onChange = { refresh() }
        refresh()
        if (wantStart) begin()   // 從「顯示在其他應用程式上層」設定頁回來，接著往下走
    }
    override fun onDestroy() { CaptionService.onChange = null; super.onDestroy() }

    private fun refresh() {
        if (busy) return
        val on = CaptionService.running
        go.text = if (on) "停止" else "開始"
        st.text = CaptionService.status.ifEmpty { if (Models(this, prefs.getString("lang", "")!!).missing.isEmpty()) "按開始，再去播放任何影片"
            else "第一次使用會下載約 1.4 GB 模型，建議用 Wi-Fi" }
    }

    fun toggle() {
        if (CaptionService.running) stopService(Intent(this, CaptionService::class.java)) else begin()
    }

    private fun begin() {
        if (busy) return
        if (!Settings.canDrawOverlays(this)) {
            if (wantStart) { wantStart = false; st.text = "需要允許「顯示在其他應用程式上層」，字幕才能浮在影片上"; return }
            wantStart = true
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            return
        }
        wantStart = false
        val need = buildList {
            add(Manifest.permission.RECORD_AUDIO)
            if (Build.VERSION.SDK_INT >= 33) add(Manifest.permission.POST_NOTIFICATIONS)
        }.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (need.isNotEmpty()) { requestPermissions(need.toTypedArray(), 1); return }
        prepare()
    }

    override fun onRequestPermissionsResult(c: Int, p: Array<out String>, r: IntArray) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) prepare()
        else st.text = "需要「錄音」權限才能取得影片聲音。請到 設定 → 應用程式 → 即時字幕 → 權限 開啟"
    }

    private fun prepare() {
        val m = Models(this, prefs.getString("lang", "")!!)
        if (m.missing.isEmpty()) { consent(); return }
        busy = true; go.isEnabled = false; go.text = "下載中"
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        thread {
            val err = try { m.download { t -> runOnUiThread { st.text = t } }; null } catch (e: Exception) { e.message ?: "下載失敗" }
            runOnUiThread {
                busy = false; go.isEnabled = true
                window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                CaptionService.status = ""
                refresh()
                if (err == null) consent() else st.text = err
            }
        }
    }

    private fun consent() {
        val pm = getSystemService(MediaProjectionManager::class.java)
        // 要擷取的是整支手機的聲音，直接選「整個螢幕」
        startActivityForResult(if (Build.VERSION.SDK_INT >= 34) pm.createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay())
            else pm.createScreenCaptureIntent(), 2)
    }

    override fun onActivityResult(c: Int, r: Int, d: Intent?) {
        if (c != 2) return
        if (r != RESULT_OK || d == null) { st.text = "要允許擷取，才能聽到影片的聲音（畫面不會被錄下）"; return }
        CaptionService.status = "載入模型中…"
        startForegroundService(Intent(this, CaptionService::class.java).putExtra("code", r).putExtra("data", d))
    }
}
