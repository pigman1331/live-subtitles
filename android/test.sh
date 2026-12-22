P=tw.pigman.subs; D=/sdcard/Android/data/$P/files
adb install -r test.apk || exit 1
for x in RECORD_AUDIO POST_NOTIFICATIONS; do adb shell pm grant $P android.permission.$x; done
adb shell appops set $P SYSTEM_ALERT_WINDOW allow
adb shell appops set $P PROJECT_MEDIA allow
adb shell mkdir -p $D
for f in jfk.raw ja.raw fr.raw ted.wav; do adb push $f $D/ > /dev/null; done
adb shell am start -W -n $P/.MainActivity > /dev/null; sleep 5; adb exec-out screencap -p > home.png
adb shell am force-stop $P; adb logcat -c
adb shell am start -n $P/.MainActivity --es test file
for i in $(seq 90); do sleep 10; adb logcat -d | grep -qE "FILEDONE|FILEFAIL|FATAL|Fatal signal" && break; done
adb shell am force-stop $P; sleep 2
adb shell am start -n $P/.MainActivity --es test live
for i in $(seq 60); do sleep 3; adb logcat -d | grep -q PLAYING && break; done
adb shell input keyevent HOME; sleep 25
for i in 1 2 3 4; do adb exec-out screencap -p > live$i.png; sleep 3; done
sleep 20
adb logcat -d | grep -E "SUBS|FATAL|Fatal signal|AndroidRuntime|DEBUG  *:" | tail -100 | tee subs.log
echo "==== mem"; adb shell dumpsys meminfo $P | grep -E "TOTAL" | head -2
grep -q "FILE .*ms" subs.log && grep -q "FILEFR .*ms" subs.log && grep -q "LIVE .*ms" subs.log
