"""CI 用：把虛擬喇叭取消靜音，並獨立確認播放與系統收音是否有聲音。"""
import sys, threading, time, wave, winsound
import numpy as np
import pyaudiowpatch as pa
from pycaw.pycaw import AudioUtilities

wav = sys.argv[1]
w = wave.open(wav)
d = np.frombuffer(w.readframes(w.getnframes()), np.int16)
print("wav", w.getparams(), "peak", np.abs(d.astype(int)).max())
v = AudioUtilities.GetSpeakers().EndpointVolume
print("before mute", v.GetMute(), "vol", v.GetMasterVolumeLevelScalar())
v.SetMute(0, None)
v.SetMasterVolumeLevelScalar(1.0, None)
p = pa.PyAudio()
lb = p.get_default_wasapi_loopback()
for i in range(p.get_device_count()):
    x = p.get_device_info_by_index(i)
    print(i, x["name"], x["maxInputChannels"], x["maxOutputChannels"], x["defaultSampleRate"], x["hostApi"])
cands = {lb["index"]} | {i for i in range(p.get_device_count()) if "CABLE Output" in p.get_device_info_by_index(i)["name"]}
for i in sorted(cands):
    x = p.get_device_info_by_index(i)
    for fmt, dt in ((pa.paInt16, np.int16), (pa.paFloat32, np.float32)):
        try:
            peak = [0.0]
            def cb(data, *_):
                a = np.frombuffer(data, dt)
                peak[0] = max(peak[0], float(np.abs(a.astype(np.float64)).max()) / (32768 if dt is np.int16 else 1))
                return None, pa.paContinue
            s = p.open(format=fmt, channels=x["maxInputChannels"], rate=int(x["defaultSampleRate"]), input=True, input_device_index=i, stream_callback=cb)
            winsound.PlaySound(wav, winsound.SND_FILENAME)
            s.close()
            print("REC", i, x["name"], dt.__name__, "peak", round(peak[0], 4))
        except Exception as e:
            print("REC", i, x["name"], "ERR", e)
