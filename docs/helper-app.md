# Mofixtool Helper — app yar oo Android ah oo loogu talagalay guided tests

Stock Android shell (`adb shell`) ma bixiyo touch-grid, xogta sensor-yada ee
tooska ah, sawir kamarad ah, ama speaker→mic loop. Sidaas darteed tijaabooyinkaas
waxaa lagu sameeyaa app yar (`so.mofix.helper`) oo teleefanka lagu rakibo inta
baaritaanku socdo, kadibna la saaro.

PC side-ka waa diyaar: `mofixtool/diagnostics/helper.py` (protocol + adb) iyo
`mofixtool/diagnostics/guided.py` (go'aanka PASS/WARN/FAIL). App-ku wuxuu
**kaliya** cabbiraa oo soo celiyaa xog ceeriin ah — go'aanku wuxuu ka dhacaa PC-ga,
si thresholds loo beddeli karo iyadoon app-ka dib loo rakibin.

## 1. Protocol-ka (version 1) — waa inuu la mid ahaadaa Python-ka

**Bilaabid** (PC → teleefan):

```
adb shell am start -W -n so.mofix.helper/.RunTestActivity \
    --es mofix.test touch --es mofix.session 3f9a1c2b7d10 \
    --ei mofix.cols 4 --ei mofix.rows 6 --ei mofix.timeout 60
```

| test         | params (extras)                         |
|--------------|-----------------------------------------|
| `touch`      | `mofix.cols`, `mofix.rows`, `mofix.timeout` (int) |
| `sensors`    | `mofix.seconds` (int)                   |
| `camera`     | `mofix.facing` = `all` \| `back` \| `front` |
| `audio_loop` | `mofix.tone_hz` (int)                   |

**Natiijo** (teleefan → PC), labada kanaal labadaba:

1. Fayl: `getExternalFilesDir(null)/results/<session>.json`
   = `/sdcard/Android/data/so.mofix.helper/files/results/<session>.json`
   (PC: `adb shell cat`, kadib `rm -f`).
2. Logcat (fallback, OEM-yada qaar ayaa xira `Android/data`):
   tag `MofixHelper`, level INFO, JSON-ka oo base64 ah, chunk ≤ 3000 xaraf:
   `MOFIX_RESULT <session> <n>/<total> <base64>`

```json
{"protocol": 1, "session": "3f9a1c2b7d10", "test": "touch",
 "status": "pass", "started": 1761768000.1, "finished": 1761768031.7,
 "data": {"cols": 4, "rows": 6, "hit": [0, 1, 2, 3]},
 "errors": []}
```

`status`: `pass | fail | warn | skip | aborted`. PC-gu wuxuu isticmaalaa oo kaliya
`aborted`/`skip`; PASS/WARN/FAIL wuxuu ka xisaabiyaa `data`.

**`data` tijaabo kasta** (magacyada fields-ka waa in sax loo qoraa):

| test | data |
|------|------|
| `touch` | `cols`, `rows`, `hit`: liiska index-yada (row*cols+col) ee la taabtay |
| `sensors` | `accelerometer {present, samples, magnitude_mean}`, `gyroscope {present, samples, max_abs}`, `proximity {present, near, far, max_range}` |
| `camera` | `cameras: [{id, facing, opened, captured, focus_ms, mean_luma (0-255), error}]` |
| `audio_loop` | `paths: [{output, input, tone_hz, detected_hz, snr_db, peak_dbfs}]` |

## 2. Qaab-dhismeedka project-ka (Kotlin) — `helper-app/`

AGP 9.2.1 (Kotlin built-in) · Gradle 9.7.1 (wrapper) · compileSdk 36 ·
minSdk 24 · targetSdk 35. **Dependency ma leh** (Activity + Views caadi ah iyo
framework APIs), sidaas darteed offline ayuu ku dhismaa, APK-guna ~1 MB.

```
helper-app/
  settings.gradle.kts  build.gradle.kts  gradle.properties
  gradlew  gradlew.bat  gradle/wrapper/
  dist/mofix-helper-0.2.0-debug.apk     # APK-ga la dhisay
  app/
    build.gradle.kts            # so.mofix.helper, versionCode 1 (>= MIN_VERSION_CODE)
    src/main/AndroidManifest.xml
    src/main/java/so/mofix/helper/
      RunTestActivity.kt        # entry: extras → tijaabada; back = aborted
      ResultWriter.kt           # JSON → fayl (tmp+rename) + logcat base64 chunks
      tests/
        HelperTest.kt           # interface + Ui (midabada desktop-ka)
        TouchTest.kt            # TouchGridView; Volume↓ = dhammee hore
        SensorTest.kt           # 3 tallaabo: flat → wareeji → proximity
        CameraTest.kt           # Camera2 → ImageReader YUV (wax lama kaydiyo), AF timing, luma
        AudioLoopTest.kt        # 0.5 s aamus + 1.5 s tone; Goertzel → detected_hz, snr_db
```

Qodobada muhiimka ah ee koodka:
- `AndroidManifest.xml`: `RunTestActivity` waa `exported="true"` (si `am start`
  u furo); permissions: CAMERA, RECORD_AUDIO, MODIFY_AUDIO_SETTINGS. **INTERNET ma
  jiro** — xogtu teleefanka kama baxdo adb mooyee.
- `ResultWriter.kt`: protocol-ka (fayl `.tmp` → rename, kadib logcat base64
  chunks 3000 xaraf). Waa inuu la mid ahaado `diagnostics/helper.py`.
- `RunTestActivity.kt`: hal tijaabo run kasta; natiijo hal mar oo kaliya;
  Back = `aborted`; haddii activity-ga la dilo (force-stop) = `aborted`.
- Go'aanka PASS/FAIL **app-ka kuma jiro** — app-ku wuxuu soo celiyaa xog ceeriin ah.

Tijaabo kasta (teleefanka dushiisa):
- **touch**: grid full-screen; unug kasta cagaar marka la taabto. Wuu dhammaadaa
  marka dhammaan la taabto, timeout, ama **Volume ↓** (unug dhintay weligiis lama
  taabto, sidaas ayaa hore loogu dhammeeyaa).
- **sensors**: 3 tallaabo shaashadda ku qoran — "dhig miiska" (accel), "wareeji"
  (gyro), "gacanta saar sare kadib ka qaad" (proximity near → far).
- **camera**: Camera2 → ImageReader YUV (sawir **lama kaydiyo**), AF trigger →
  `focus_ms`, celceliska Y = `mean_luma`. Kamarad kasta (ama `back`/`front`).
- **audio_loop**: 0.5 s aamus (noise floor) + 1.5 s tone speaker-ka; mic
  (UNPROCESSED haddii la taageero) → Goertzel → `detected_hz`, `snr_db`, `peak_dbfs`.
  Volume-ka media 80% inta tijaabadu socoto, kadib waa la soo celiyaa.

## 3. Tallaabo tallaabo: dhis oo rakib

Kombiyuutarkan wuxuu horey u leeyahay `D:\Dev\Android\Sdk` (platforms 33–37,
build-tools 36/37), Android Studio `jbr` (JDK) iyo `D:\Dev\gradle` (cache).

1. **Project-ku waa diyaar**: `D:\mofixtool\helper-app` — Android Studio → Open,
   ama command line hoose.
2. **Dhis APK debug**:
   ```powershell
   cd D:\mofixtool\helper-app
   .\gradlew.bat assembleDebug
   # -> app\build\outputs\apk\debug\app-debug.apk
   ```
   Nuqul diyaar ah: `helper-app\dist\mofix-helper-0.2.0-debug.apk`.
   Dukaan ahaan, isticmaal release APK oo lagu saxiixay fure dukaanka
   (`assembleRelease` + `signingConfigs`), si cid kale u beddeli karin app-ka.
3. **Diyaari teleefanka**: Settings → About → taabo *Build number* 7 jeer →
   Developer options → *USB debugging* shid → ku xir USB → oggolow "Allow USB debugging".
   Hubi: `python -m mofixtool devices` → mode `normal`.
4. **Rakib** (permissions-ka camera/mic waa la siinayaa `-g` awgeed):
   ```powershell
   python -m mofixtool helper install <serial> helper-app\dist\mofix-helper-0.2.0-debug.apk
   python -m mofixtool helper status <serial>
   ```
   (isla shaqada: `adb -s <serial> install -r -g app-debug.apk`)
5. **Tijaabi hal tijaabo**, kadib dhammaan:
   ```powershell
   python -m mofixtool helper test <serial> --test touch
   python -m mofixtool diagnose <serial> --guided
   ```
   GUI: Baaritaan → calaamadee *Guided (helper app)* → Bilow baaritaan.
6. **Ka saar** marka la dhammeeyo (teleefanka macmiilka ha ku harin):
   `adb -s <serial> uninstall so.mofix.helper`

   `adb` wuxuu ku jiraa `D:\Dev\Android\Sdk\platform-tools\` — deji
   `MOFIX_ADB=D:\Dev\Android\Sdk\platform-tools\adb.exe` ama ku dar PATH.

**Emulator-ka lagu tijaabiyay** (Medium_Phone, Android 14): install/status,
touch (1×1 iyo 2×2 + Volume↓), sensors (`adb emu sensor set gyroscope/proximity`),
camera (front + back, AF + luma), audio_loop (emulator `-no-audio` → FAIL, sidii la
filayay). Teleefan dhab ah weli laguma tijaabin.

## 4. Cilad-raadin

| Calaamad | Sabab / xal |
|----------|-------------|
| `helper status` → installed=False | APK lama rakibin, ama package name ma aha `so.mofix.helper` |
| `Helper-ka lama furi karo` | `RunTestActivity` `exported="true"` ma aha, ama magaca activity-ga waa khalad |
| Timeout | Shaashaddu way xirnayd / farsamayaqaanku ma dhammaystirin; fur shaashadda kahor |
| `source = logcat` mar walba | OEM-ku wuxuu xiray `Android/data`; caadi waa — fallback-ku waa shaqeeyaa |
| Kamarad `opened=false` `CAMERA_DISABLED` | MDM/policy ayaa xiray kamarada, ma aha hardware |
