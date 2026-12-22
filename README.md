# 即時字幕

把影片的聲音變成繁體中文字幕。辨識與翻譯都在自己的裝置上執行，模型下載一次後不需網路。

- **Windows**：[下載](https://github.com/pigman1331/live-subtitles/releases/latest)，解壓縮後執行 `LiveSubtitles.exe`。抓電腦正在播放的聲音，字幕浮在任何影片上。
- **Android**：[下載 APK](https://github.com/pigman1331/live-subtitles/releases/latest)（Android 10 以上、記憶體 6 GB 以上）。字幕浮在任何 App 上。Netflix 等禁止擷取聲音的 App 無法使用。
- **iPhone／網頁**：https://pigman1331.github.io/live-subtitles/ 。可開影片檔，或用麥克風聽其他裝置播放的聲音。

| | 語音辨識 | 翻譯 |
|---|---|---|
| Windows | faster-whisper small | Hy-MT2 1.8B（llama.cpp） |
| Android | SenseVoice／whisper-base（sherpa-onnx） | Hy-MT2 1.8B（llama.cpp） |
| 網頁 | whisper-base（transformers.js） | Hy-MT2 1.8B（wllama），備援 opus-mt |

`windows/` 是電腦版，`android/` 是 Android 版，`web/` 是網頁版；推送到 main 會自動打包、用真實語音測試並發布。
