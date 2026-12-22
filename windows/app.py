"""即時字幕：把電腦正在播放的任何聲音，離線翻譯成懸浮字幕。"""
import json, os, sys, threading, time, traceback

if sys.stdout is None:  # 視窗程式沒有主控台
    sys.stdout = sys.stderr = open(os.devnull, "w")

from PySide6.QtCore import Qt, QTimer, Signal, QObject, QRectF, QPointF
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetricsF, QIcon, QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QMenu, QMessageBox, QProgressBar, QPushButton, QSlider, QSystemTrayIcon, QVBoxLayout,
                               QWidget)

import engine

CFG_PATH = engine.DATA_DIR / "config.json"
DEFAULT = dict(source="", target="zh", model="small", size=34, dim=55, show_src=True, gpu=True, box=None)
SOURCES = [("", "自動判斷"), ("en", "英文"), ("ja", "日文"), ("ko", "韓文"), ("zh", "中文"), ("fr", "法文"),
           ("de", "德文"), ("es", "西班牙文"), ("th", "泰文"), ("vi", "越南文"), ("it", "義大利文"),
           ("pt", "葡萄牙文"), ("ru", "俄文"), ("id", "印尼文")]


def load_cfg():
    try:
        return {**DEFAULT, **json.loads(CFG_PATH.read_text("utf-8"))}
    except Exception:
        return dict(DEFAULT)


def wrap(text, fm, width):
    """英文按單字、中日文按字換行。"""
    import re
    lines, cur = [], ""
    for tok in re.findall(r"[A-Za-zÀ-ɏЀ-ӿ0-9'’\-.,!?%$:;]+\s*|.", text):
        if cur and fm.horizontalAdvance((cur + tok).rstrip()) > width and tok not in "，。！？、；：」』）…":
            lines.append(cur.rstrip())
            cur = tok.lstrip()
        else:
            cur += tok
    return lines + [cur.rstrip()] if cur.strip() else lines


class Overlay(QWidget):
    moved = Signal()

    def __init__(self, cfg):
        super().__init__()
        self.cfg, self.locked = cfg, True
        self.text = self.src = ""
        self.until = 0
        self.drag = None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.apply_flags()
        self.place()
        self.timer = QTimer(self, interval=500, timeout=self.tick)
        self.timer.start()

    def apply_flags(self):
        f = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        if self.locked:
            f |= Qt.WindowTransparentForInput
        self.setWindowFlags(f)

    def place(self):
        box = self.cfg.get("box")
        if box and any(s.geometry().contains(box[0] + box[2] // 2, box[1] + box[3] // 2)
                       for s in QApplication.screens()):
            self.setGeometry(*box)
            return
        g = QApplication.primaryScreen().availableGeometry()
        w, h = int(g.width() * .76), max(170, int(g.height() * .22))
        self.setGeometry(g.x() + (g.width() - w) // 2, g.bottom() - h - 24, w, h)

    def set_locked(self, v):
        self.locked = v
        vis = self.isVisible()
        self.apply_flags()
        if vis:
            self.show()
        self.update()

    def say(self, text, src):
        self.text, self.src = text, src
        self.until = time.time() + max(4, min(10, len(text) * .28))
        self.update()

    def tick(self):
        if self.text and time.time() > self.until:
            self.text = self.src = ""
            self.update()
        if self.isVisible() and os.name == "nt":  # 影片切到全螢幕時保持在最上層
            import ctypes
            ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(int(self.winId())), ctypes.c_void_p(-1),
                                              0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        text, src = self.text, self.src
        if not self.locked:
            p.fillRect(self.rect(), QColor(20, 24, 30, 120))
            p.setPen(QPen(QColor("#FFD84D"), 2, Qt.DashLine))
            p.drawRect(self.rect().adjusted(1, 1, -2, -2))
            text, src = text or "拖曳移動字幕，拖右下角改大小", src or "調好後按「固定位置」"
        if not text and not src:
            return
        size = self.cfg["size"]
        fam = ["Microsoft JhengHei UI", "Noto Sans CJK TC", "sans-serif"]
        big, small = QFont(fam, -1), QFont(fam, -1)
        big.setPixelSize(size)
        big.setWeight(QFont.Bold)
        small.setPixelSize(max(13, int(size * .5)))
        rows = [(l, big, QColor("white")) for l in wrap(text, QFontMetricsF(big), self.width() - 60)[-3:]]
        if src and self.cfg["show_src"] and src != text:
            rows += [(l, small, QColor("#FFD84D")) for l in wrap(src, QFontMetricsF(small), self.width() - 60)[-2:]]
        fms = [QFontMetricsF(f) for _, f, _ in rows]
        hs = [fm.height() * 1.04 for fm in fms]
        ws = [fm.horizontalAdvance(r[0]) for fm, r in zip(fms, rows)]
        H, W = sum(hs), max(ws)
        y = self.height() - H - 14
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, int(self.cfg["dim"] * 2.55)))
        p.drawRoundedRect(QRectF((self.width() - W) / 2 - 20, y - 8, W + 40, H + 16), 12, 12)
        for (t, f, c), fm, h, w in zip(rows, fms, hs, ws):
            path = QPainterPath()
            path.addText(QPointF((self.width() - w) / 2, y + fm.ascent()), f, t)
            p.strokePath(path, QPen(QColor(0, 0, 0, 230), max(2, f.pixelSize() * .13), Qt.SolidLine, Qt.RoundCap,
                                    Qt.RoundJoin))
            p.fillPath(path, c)
            y += h

    def mousePressEvent(self, e):
        r = self.rect()
        corner = e.position().x() > r.width() - 40 and e.position().y() > r.height() - 40
        self.drag = (corner, e.globalPosition().toPoint(), self.geometry())

    def mouseMoveEvent(self, e):
        if self.drag:
            corner, p0, g = self.drag
            d = e.globalPosition().toPoint() - p0
            if corner:
                self.resize(max(320, g.width() + d.x()), max(110, g.height() + d.y()))
            else:
                self.move(g.topLeft() + d)

    def mouseReleaseEvent(self, _):
        self.drag = None
        g = self.geometry()
        self.cfg["box"] = [g.x(), g.y(), g.width(), g.height()]
        self.moved.emit()


class Bridge(QObject):
    ev = Signal(str, object)


def make_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#171C23"))
    p.drawRoundedRect(2, 8, 60, 48, 10, 10)
    p.setBrush(QColor("white"))
    p.drawRoundedRect(12, 28, 40, 7, 3, 3)
    p.setBrush(QColor("#FFD84D"))
    p.drawRoundedRect(18, 41, 28, 6, 3, 3)
    p.end()
    return QIcon(pm)


STYLE = """
QWidget{background:#171C23;color:#E9EDF2;font-family:'Microsoft JhengHei UI';font-size:14px}
QPushButton{background:#28313C;border:0;border-radius:7px;padding:9px 14px}
QPushButton:hover{background:#344050} QPushButton:disabled{color:#758292}
QPushButton#go{background:#FFD84D;color:#171C23;font-size:17px;font-weight:700;padding:13px}
QPushButton#go:hover{background:#FFE27A} QPushButton#go:disabled{background:#5C5538;color:#C9C3A8}
QComboBox{background:#28313C;border:0;border-radius:6px;padding:7px 10px}
QComboBox QAbstractItemView{background:#28313C;selection-background-color:#46566A}
QProgressBar{background:#28313C;border:0;border-radius:4px;height:8px} QProgressBar::chunk{background:#FFD84D;border-radius:4px}
QLabel#st{color:#A9B5C3} QLabel#err{color:#FF9C8A}
QSlider::groove:horizontal{height:4px;background:#3A4654;border-radius:2px}
QSlider::handle:horizontal{background:#FFD84D;width:16px;margin:-6px 0;border-radius:8px}
"""


class Panel(QWidget):
    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        self.br = Bridge()
        self.br.ev.connect(self.on_event)
        self.pipe = engine.Pipeline(self.cfg, self.br.ev.emit)
        self.overlay = Overlay(self.cfg)
        self.overlay.moved.connect(self.save)
        self.state = "idle"
        self.lags = 0
        self.setWindowTitle("即時字幕")
        self.setWindowIcon(make_icon())
        self.setStyleSheet(STYLE)
        self.setFixedWidth(400)

        self.go = QPushButton("開始翻譯", objectName="go", clicked=self.toggle)
        self.st = QLabel("按開始，然後播放任何影片", objectName="st", wordWrap=True)
        self.bar = QProgressBar(textVisible=False, visible=False)
        self.src = self.combo(SOURCES, "source")
        self.dst = self.combo([(k, v[0]) for k, v in engine.TARGETS.items()], "target")
        self.mdl = self.combo([(k, v[1]) for k, v in engine.ASR_MODELS.items()], "model")
        self.size = self.slider(18, 80, "size")
        self.dim = self.slider(0, 100, "dim")
        self.show_src = QCheckBox("同時顯示原文", checked=self.cfg["show_src"])
        self.show_src.toggled.connect(lambda v: self.set("show_src", v))
        self.lock = QPushButton("調整字幕位置", clicked=self.toggle_lock)
        self.export = QPushButton("匯出字幕檔", clicked=self.save_srt, enabled=False)

        form = QFormLayout(verticalSpacing=10)
        for a, b in (("影片語言", self.src), ("翻譯成", self.dst), ("辨識品質", self.mdl), ("字幕大小", self.size),
                     ("底色濃度", self.dim), ("", self.show_src)):
            form.addRow(a, b)
        row = QHBoxLayout()
        row.addWidget(self.lock)
        row.addWidget(self.export)
        lay = QVBoxLayout(self, spacing=12)
        lay.setContentsMargins(20, 20, 20, 20)
        for w in (self.go, self.st, self.bar):
            lay.addWidget(w)
        lay.addLayout(form)
        lay.addLayout(row)

        self.tray = QSystemTrayIcon(make_icon(), self)
        m = QMenu()
        self.tray_go = QAction("開始翻譯", m, triggered=self.toggle)
        m.addAction(self.tray_go)
        m.addAction(QAction("開啟控制面板", m, triggered=self.front))
        m.addAction(QAction("結束程式", m, triggered=self.quit))
        self.menu = m
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: r == QSystemTrayIcon.Trigger and self.front())
        self.tray.show()

    def combo(self, items, key):
        c = QComboBox()
        for k, label in items:
            c.addItem(label, k)
        c.setCurrentIndex(max(0, c.findData(self.cfg[key])))
        c.currentIndexChanged.connect(lambda _: self.set(key, c.currentData()))
        return c

    def slider(self, a, b, key):
        s = QSlider(Qt.Horizontal, minimum=a, maximum=b, value=self.cfg[key])
        s.valueChanged.connect(lambda v: self.set(key, v))
        return s

    def set(self, k, v):
        self.cfg[k] = v
        self.overlay.update()
        self.save()

    def save(self):
        try:
            engine.DATA_DIR.mkdir(parents=True, exist_ok=True)
            CFG_PATH.write_text(json.dumps(self.cfg, ensure_ascii=False), "utf-8")
        except OSError:
            pass

    def front(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def set_state(self, s):
        self.state = s
        label = {"idle": "開始翻譯", "loading": "準備中…", "on": "停止", "stopping": "停止中…"}[s]
        self.go.setText(label)
        self.tray_go.setText(label)
        for w in (self.go, self.tray_go):
            w.setEnabled(s in ("idle", "on"))
        self.mdl.setEnabled(s == "idle")

    def toggle(self):
        if self.state == "idle":
            self.set_state("loading")
            self.st.setObjectName("st")
            self.st.setStyleSheet("")
            self.st.setText("準備中…")
            threading.Thread(target=self._load, daemon=True).start()
        elif self.state == "on":
            self.set_state("stopping")
            threading.Thread(target=self._stop, daemon=True).start()

    def _load(self):
        try:
            self.pipe.load()
            self.br.ev.emit("ready", None)
            self.pipe.start()
        except Exception as e:
            engine.DATA_DIR.mkdir(parents=True, exist_ok=True)
            (engine.DATA_DIR / "error.log").write_text(traceback.format_exc(), "utf-8")
            msg = "首次使用要連網下載模型，請檢查網路" if "HTTPSConnection" in str(e) else str(e)
            self.br.ev.emit("fail", msg)

    def _stop(self):
        self.pipe.stop()
        self.br.ev.emit("stopped", None)

    def on_event(self, kind, x):
        if kind == "status":
            self.st.setText(x)
            self.bar.hide()
        elif kind == "progress":
            label, a, b = x
            self.st.setText(f"{label}　{a / 1e6:.0f} / {b / 1e6:.0f} MB（只需下載一次）")
            self.bar.setMaximum(1000)
            self.bar.setValue(int(a / b * 1000))
            self.bar.show()
        elif kind == "ready":
            self.bar.hide()
            self.lags = 0
            self.set_state("on")
            self.st.setText("可以播放影片了")
            self.overlay.show()
            self.overlay.say("字幕已就緒，播放影片吧", "")
        elif kind == "line":
            self.overlay.say(x["text"], x["src"])
            self.export.setEnabled(True)
        elif kind == "lag":
            self.lags += 1
            if self.lags == 5 and self.cfg["model"] != "base":
                self.st.setText("電腦有點跟不上，建議停止後把辨識品質改為較快的選項")
        elif kind in ("fail", "error"):
            self.st.setStyleSheet("color:#FF9C8A")
            self.st.setText(x)
            if kind == "fail":
                self.bar.hide()
                self.set_state("idle")
        elif kind == "stopped":
            self.set_state("idle")
            self.st.setText("已停止")
            if self.overlay.locked:
                self.overlay.hide()

    def toggle_lock(self):
        lock = not self.overlay.locked
        self.overlay.set_locked(lock)
        self.lock.setText("調整字幕位置" if lock else "固定位置")
        self.overlay.setVisible(not lock or self.state == "on")

    def save_srt(self):
        path, _ = QFileDialog.getSaveFileName(self, "匯出字幕檔", time.strftime("字幕 %Y-%m-%d %H%M.srt"), "SRT (*.srt)")
        if path:
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write(engine.to_srt(list(self.pipe.lines)))

    def closeEvent(self, e):
        self.quit()

    def quit(self):
        self.save()
        self.tray.hide()
        self.overlay.hide()
        if self.pipe.cap:
            self.pipe.cap.stop_ev.set()
        if self.pipe.mt:
            self.pipe.mt.close()
        os._exit(0)


def selftest(wavs, out):
    """無介面實測：餵真實語音檔，輸出字幕與耗時。"""
    from faster_whisper.audio import decode_audio
    import numpy as np
    log, res = [], {}
    cfg = {**DEFAULT, "realtime": False}
    try:
        pipe = engine.Pipeline(cfg, lambda k, x: log.append(f"{k}: {x}") if k in ("log", "error", "status") else None)
        t = time.time()
        pipe.load()
        res["load_s"] = round(time.time() - t, 1)
        for w in wavs:
            a = np.concatenate([decode_audio(w), np.zeros(engine.SR * 2, np.float32)])
            pipe.start(capture=False)
            t = time.time()
            for i in range(0, len(a), 1600):  # 照真實播放速度餵，量到的延遲才準
                time.sleep(max(0, t + i / engine.SR - time.time()))
                pipe.seg.feed(a[i:i + 1600])
            pipe.stop()
            res[os.path.basename(w)] = dict(audio_s=round(len(a) / engine.SR, 1), proc_s=round(time.time() - t, 1),
                                            lines=pipe.lines)
        pipe.close()
    except Exception:
        res["error"] = traceback.format_exc()
    res["log"] = log
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    os._exit(1 if "error" in res else 0)


def looptest(out, wav):
    """真的從喇叭播放，再用錄系統聲音的方式抓回來辨識。"""
    import winsound
    log, res = [], {}
    try:
        pipe = engine.Pipeline(dict(DEFAULT), lambda k, x: log.append(f"{k}: {x}") if k != "progress" else None)
        pipe.load()
        pipe.start()
        time.sleep(2)
        t = time.time()
        winsound.PlaySound(wav, winsound.SND_FILENAME)
        res["play_s"] = round(time.time() - t, 1)
        time.sleep(6)   # 超過 4 秒靜音，順便測重新開啟裝置
        winsound.PlaySound(wav, winsound.SND_FILENAME)
        time.sleep(4)
        c = pipe.cap
        res["cap"] = dict(peak=c.peak, frames=c.frames, errors=c.errors[:5])
        pipe.stop()
        res["lines"] = pipe.lines
        pipe.close()
    except Exception:
        res["error"] = traceback.format_exc()
    res["log"] = log
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    os._exit(0 if len(res.get("lines", [])) >= 2 else 1)


def shots(folder):
    """輸出介面截圖供檢查。"""
    app = QApplication.instance()
    w = Panel()
    w.show()
    w.overlay.setGeometry(0, 0, 1200, 240)
    w.overlay.say("所以，我的美國同胞們，不要問國家能為你做什麼，要問你能為國家做什麼。",
                  "And so, my fellow Americans, ask not what your country can do for you, ask what you can do for your country.")
    app.processEvents()
    w.grab().save(os.path.join(folder, "panel.png"))
    w.overlay.grab().save(os.path.join(folder, "overlay.png"))
    os._exit(0)


def main():
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        selftest(sys.argv[i + 2:], sys.argv[i + 1])
    if "--looptest" in sys.argv:
        looptest(*sys.argv[-2:])
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if "--shots" in sys.argv:
        shots(sys.argv[-1])
    w = Panel()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
