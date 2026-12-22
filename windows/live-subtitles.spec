from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
datas = collect_data_files("faster_whisper") + collect_data_files("opencc") + [("llama", "llama")]
bins = collect_dynamic_libs("ctranslate2") + collect_dynamic_libs("onnxruntime")
a = Analysis(["app.py"], datas=datas, binaries=bins, hiddenimports=["pyaudiowpatch", "soxr"],
             excludes=["tkinter", "matplotlib"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="LiveSubtitles", console=False, icon="icon.ico")
COLLECT(exe, a.binaries, a.datas, name="LiveSubtitles")
