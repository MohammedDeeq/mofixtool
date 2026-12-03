# Mofixtool

[🇬🇧 English](README.md)

Nidaam desktop ah oo **100% Python** ku dhisan, oo loogu talagalay dukaanka
teleefannada: aqoonsi, baaritaan (software iyo hardware), dayactir software,
shub firmware rasmi ah, backup, iyo maamul tikidh — dhammaantood si ammaan ah.

> **Xadaynta amniga:** Mofixtool **kama gudbo** amniga account-ka Google/Samsung
> (FRP). Wuxuu **ogaadaa** xaaladda account-ka xiran, kadibna milkiilaha u hagaa
> **recovery-ga rasmiga ah**. Factory reset wuxuu shaqeeyaa kaliya marka
> **consent + caddaynta milkiyadda** la dhammaystiray.

## 📸 Screenshots

<table>
  <tr>
    <td align="center"><b>Guddiga — qalabka ku xiran</b><br><img src="docs/screenshots/1796016918539_image.png" alt="Guddiga" width="100%"></td>
    <td align="center"><b>Baaritaanka cilladaha</b><br><img src="docs/screenshots/1796017008508_image.png" alt="Baaritaan" width="100%"></td>
  </tr>
  <tr>
    <td align="center"><b>Hagaajinta software</b><br><img src="docs/screenshots/1796016907334_image.png" alt="Hagaajin" width="100%"></td>
    <td align="center"><b>Shub firmware rasmi ah (consent wizard)</b><br><img src="docs/screenshots/1796016943244_image.png" alt="Firmware" width="100%"></td>
  </tr>
</table>

## Waxa uu qabto

| Qayb | Shaqo |
|------|-------|
| **Aqoonsi** | ADB / Fastboot / Recovery mode detection, getprop, xog qalab |
| **Hardware** | Batteri (caafimaad/korontada), network (Wi-Fi/data/SIM/signal), audio/mic, shaashad/crash, kayd, fingerprint (sensor out of order / flex) |
| **Software** | Bootloop/crash detection + fix plan (least-destructive first) |
| **Firmware** | Stock ROM library leh SHA-256 + pre-flight, flash (fastboot/heimdall) |
| **Reset** | Factory reset leh consent gate; FRP detection + recovery guidance |
| **Backup** | Media (DCIM/Download/Pictures), xiriirro, liiska apps → AES-256-GCM, furaha ku xiran tikidhka, restore, auto-expiry |
| **Maamul** | SQLite: macaamiil, qalab, tikidh, consent, jobs, diagnostics |
| **Warbixin** | HTML/text report oo macmiilka la siin karo |

## Rakibid

Baahida: **Python 3.10+** iyo **Android platform-tools** (`adb`, `fastboot`).
Samsung download-mode: `heimdall` (ikhtiyaari).

```bash
# 1. platform-tools: https://developer.android.com/tools/releases/platform-tools
#    ku dar PATH-ka, ama deji MOFIX_ADB / MOFIX_FASTBOOT
pip install -r requirements.txt

# 2. hubi deegaanka
python -m mofixtool doctor
```

## Desktop app (command-ga looga maarmo)

Si aad u hesho `Mofixtool.exe` oo lagu furo **double-click** (command looma baahna):

```powershell
# 1. hal mar, dhis .exe-ga
powershell -ExecutionPolicy Bypass -File packaginguild.ps1
# -> dist\Mofixtool\Mofixtool.exe

# 2. (ikhtiyaari) shortcut desktop-ka
powershell -ExecutionPolicy Bypass -File packaging\make-shortcut.ps1
```

Kadib, `Mofixtool.exe` ama shortcut-ka desktop-ka ayaad double-click gareysaa.
Wuu u baahan yahay `adb`/`fastboot` (Android platform-tools) — si toos ayuu uga
helaa Android SDK-ga ama `MOFIX_ADB`.

## Isticmaal (CLI engine)

```bash
python -m mofixtool devices                 # qalabka ku xiran
python -m mofixtool info <serial>           # xogta qalabka
python -m mofixtool diagnose <serial> --tech "Axmed"   # baaritaan + warbixin
python -m mofixtool frp <serial>            # xaalada account-ka xiran + hage
python -m mofixtool screenlock <serial>     # quful la iloobay: qorshe soo celin (milkiile hore)
python -m mofixtool repair <serial>         # ogaanshaha cillad software + qorshe hagaajin
python -m mofixtool repair <serial> --run   # fuli tallaabooyinka ammaanka ah (xog-ilaalin)
python -m mofixtool firmware list           # firmware library
python -m mofixtool firmware add <fayl> --model SM-A145F --version ... # ku dar firmware
python -m mofixtool diagnose <serial> --guided          # + touch/sensor/kamarad/audio
python -m mofixtool helper install <serial> helper-app/dist/mofix-helper-0.2.0-debug.apk
python -m mofixtool helper test <serial> --test touch
```

Guided tests-ka (touch grid, sensors, kamarad, speaker→mic) waxay u baahan yihiin
helper app yar oo teleefanka lagu rakibo — protocol-ka, qaab-dhismeedka Kotlin iyo
tallaabooyinka dhismaha: [docs/helper-app.md](docs/helper-app.md).

GUI (PySide6) — Guddiga, Baaritaan, Firmware wizard:

```bash
python -m mofixtool.gui
```

Backup (Python API — `software/backup.py`):

```python
from mofixtool.software.backup import BackupManager

mgr = BackupManager(log=log)
res = mgr.create(device, ticket_id="T-0142", job=job)   # job: PREFLIGHT -> BACKUP
mgr.restore(res.path, "T-0142", out_dir, device=device, push_media=True)
mgr.purge_expired()                                     # > backup_retention_days
```

- Meesha: `~/.mofixtool/backups/<serial>/<timestamp>/` — `metadata.json`
  (waqti, serial, tikidh, key id, sha256 blob kasta), `manifest.bin` iyo
  `data/*.bin` (encrypted).
- Furaha: hal fure AES-256 oo random ah tikidh kasta, wuxuu ku jiraa
  `~/.mofixtool/keys/` (kana fog backups). Chunk kasta wuxuu ku xiran yahay
  tikidhka + serial + faylka, sidaas darteed beddel, kala-dhig ama go'is waa la ogaadaa.
- Auto-expiry: `backup_retention_days` (default 30, ama `MOFIX_BACKUP_DAYS`).
  Marka tikidh backup-kiisii ugu dambeeyay dhaco, furihiisa waa la tirtiraa.
- Apps: liiska oo kaliya (dib-u-rakib checklist), APK/app data lama koobiyeeyo.

Tijaabooyin (teleefan looma baahna):

```bash
python -m unittest discover -s tests
```

`diagnose` wuxuu soo saaraa warbixin HTML ah oo ku jirta `~/.mofixtool/reports/`.

## Qaab-dhismeedka koodka

```
mofixtool/
  config.py              # paths, thresholds, tool binaries
  core/
    shell.py             # subprocess helper (list args, no shell injection)
    adb.py  fastboot.py  # official-tool wrappers (parsed output)
    device.py            # Device model + Detector (polling, hotplug-ready)
    jobs.py              # Job state machine (PREFLIGHT gate before EXECUTING)
    consent.py           # ownership + data-wipe consent gate
    logbus.py            # structured, job-tagged logging
  diagnostics/
    result.py            # DiagResult / Status
    battery.py network.py audio.py display.py storage.py
    fingerprint.py       # sensor/HAL/boot-log verdict (e.g. Samsung "out of order")
    runner.py            # runs the suite -> results (guided=True adds helper tests)
    helper.py            # on-device helper app protocol (adb intent + file/logcat)
    guided.py            # touch / sensors / camera / audio loop -> DiagResult
  software/
    faults.py            # software fault detect (bootloop/panic/crash/full) + repair runner
    firmware.py          # library, SHA-256, pre-flight, flasher
    reset.py             # consented reset + FRP detection (no bypass)
    screenlock.py        # forgotten screen-lock: owner-first recovery plan
    backup.py            # encrypted backup / restore / auto-expiry
  db/store.py            # SQLite persistence
  report/builder.py      # HTML/text report
  cli.py                 # command-line entry
  gui/                   # PySide6 front-end (QThread workers, same engine)
helper-app/              # Android helper app (Kotlin) for guided tests
  dist/                  # built APK
docs/helper-app.md       # protocol + build/install steps
tests/                   # unittest, no phone needed
```

## "100% Python" micnaheedu

Dhammaan macquulka (logic), parsing, state machine, pre-flight, consent, DB,
iyo warbixinnada waa Python. Si xasilloon ayay ula hadlaan teleefanka iyagoo
maraya qalabka rasmiga ah ee `adb`/`fastboot`/`heimdall` (subprocess) — kuwaas
oo ah habka taageeray ee lagu hadlo Android. Tani waa isla habka tool-ada
caanka ah ee suuqa ay u shaqeeyaan.

## Marxaladaha xiga (lama dhamaystirin)

- Helper app-ka: tijaabi teleefanno dhab ah (Samsung/Tecno/Xiaomi), release APK
  oo lagu saxiixay furaha dukaanka.
- iOS support (`pymobiledevice3`) ee aqoonsi + backup.
