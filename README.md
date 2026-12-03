<div align="center">

<img src="https://raw.githubusercontent.com/MohammedDeeq/MohammedDeeq/main/assets/mofixtool-logo.svg" alt="Mofixtool logo" width="120" />

# Mofixtool

**Open-source phone repair & diagnostics desktop app for repair shops — 100% Python.**

Detect devices, diagnose hardware and software faults, plan safe repairs, flash official firmware,<br>
make encrypted backups and manage repair tickets — all in one place.

<a href="https://github.com/MohammedDeeq/mofixtool/stargazers"><img src="https://img.shields.io/github/stars/MohammedDeeq/mofixtool?style=for-the-badge&logo=github&color=22D3EE" alt="GitHub stars" /></a>
<img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+" />
<img src="https://img.shields.io/badge/GUI-PySide6-41CD52?style=for-the-badge&logo=qt&logoColor=white" alt="PySide6" />
<img src="https://img.shields.io/badge/Android-ADB%20%7C%20Fastboot-3DDC84?style=for-the-badge&logo=android&logoColor=white" alt="ADB and Fastboot" />
<a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-F7DF1E?style=for-the-badge" alt="MIT License" /></a>

**⭐ If Mofixtool is useful to you, please star the repo — it helps more repair shops find it.**

[🇸🇴 Ku akhri Soomaali](README.so.md)

</div>

---

> **Safety first:** Mofixtool **never bypasses** Google/Samsung account protection (FRP).
> It **detects** a locked account and guides the owner to the **official recovery** path.
> A factory reset only runs after **owner consent + proof of ownership** is completed.

## 📸 Screenshots

<table>
<tr>
<td align="center"><b>Dashboard — connected device</b><br><img src="docs/screenshots/1796016918539_image.png" alt="Dashboard" width="100%"></td>
<td align="center"><b>Fault diagnostics</b><br><img src="docs/screenshots/1796017008508_image.png" alt="Diagnostics" width="100%"></td>
</tr>
<tr>
<td align="center"><b>Software repair</b><br><img src="docs/screenshots/1796016907334_image.png" alt="Software repair" width="100%"></td>
<td align="center"><b>Official firmware flashing (consent wizard)</b><br><img src="docs/screenshots/1796016943244_image.png" alt="Firmware" width="100%"></td>
</tr>
</table>

<sub>The app interface is currently in Somali.</sub>

## ✨ Features

| Area | What it does |
|------|--------------|
| **Detection** | ADB / Fastboot / Recovery mode detection, `getprop`, device info |
| **Hardware** | Battery (health/charging), network (Wi-Fi/data/SIM/signal), audio/mic, display/crash, storage, fingerprint (sensor out of order / flex) |
| **Software** | Bootloop and crash detection + fix plan (least-destructive first) |
| **Firmware** | Stock ROM library with SHA-256 + pre-flight checks, flashing (fastboot/heimdall) |
| **Reset** | Factory reset behind a consent gate; FRP detection + official recovery guidance |
| **Backup** | Media (DCIM/Download/Pictures), contacts, app list → AES-256-GCM, key tied to the ticket, restore, auto-expiry |
| **Management** | SQLite: customers, devices, tickets, consent, jobs, diagnostics |
| **Reports** | HTML/text report you can hand to the customer |

## 🚀 Installation

Requirements: **Python 3.10+** and **Android platform-tools** (`adb`, `fastboot`).
Samsung download mode: `heimdall` (optional).

```bash
# 1. Install platform-tools: https://developer.android.com/tools/releases/platform-tools
#    Add them to PATH, or set MOFIX_ADB / MOFIX_FASTBOOT
pip install -r requirements.txt

# 2. Check your environment
python -m mofixtool doctor
```

### Desktop app (no command line needed)

Build `Mofixtool.exe` once, then open it with a **double-click**:

```powershell
# 1. Build the .exe (one time)
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# -> dist\Mofixtool\Mofixtool.exe

# 2. (optional) Create a desktop shortcut
powershell -ExecutionPolicy Bypass -File packaging\make-shortcut.ps1
```

The app needs `adb`/`fastboot` (Android platform-tools). It finds them in the Android SDK automatically, or through `MOFIX_ADB`.

## 🖥️ Usage

**GUI (PySide6)** — dashboard, diagnostics, firmware wizard:

```bash
python -m mofixtool.gui
```

**CLI engine:**

```bash
python -m mofixtool devices                         # connected devices
python -m mofixtool info <serial>                   # device info
python -m mofixtool diagnose <serial> --tech "Ahmed"  # diagnostics + report
python -m mofixtool diagnose <serial> --guided      # + touch/sensor/camera/audio tests
python -m mofixtool frp <serial>                    # locked-account status + guidance
python -m mofixtool screenlock <serial>             # forgotten screen lock: owner-first recovery plan
python -m mofixtool repair <serial>                 # detect software faults + repair plan
python -m mofixtool repair <serial> --run           # run the safe steps (data-preserving)
python -m mofixtool firmware list                   # firmware library
python -m mofixtool firmware add <file> --model SM-A145F --version ...
python -m mofixtool helper install <serial> helper-app/dist/mofix-helper-0.2.0-debug.apk
python -m mofixtool helper test <serial> --test touch
```

Guided tests (touch grid, sensors, camera, speaker→mic) use a small helper app installed on the phone. Protocol, Kotlin structure and build steps: [docs/helper-app.md](docs/helper-app.md).

`diagnose` writes an HTML report to `~/.mofixtool/reports/`.

**Backup (Python API — `software/backup.py`):**

```python
from mofixtool.software.backup import BackupManager

mgr = BackupManager(log=log)
res = mgr.create(device, ticket_id="T-0142", job=job)   # job: PREFLIGHT -> BACKUP
mgr.restore(res.path, "T-0142", out_dir, device=device, push_media=True)
mgr.purge_expired()                                       # > backup_retention_days
```

- **Location:** `~/.mofixtool/backups/<serial>/<timestamp>/` — `metadata.json` (time, serial, ticket, key id, sha256 of every blob), `manifest.bin` and `data/*.bin` (encrypted).
- **Keys:** one random AES-256 key per ticket, stored in `~/.mofixtool/keys/` (separate from backups). Every chunk is bound to the ticket + serial + file, so any change, reorder or truncation is detected.
- **Auto-expiry:** `backup_retention_days` (default 30, or `MOFIX_BACKUP_DAYS`). When a ticket's last backup expires, its key is deleted.
- **Apps:** list only (reinstall checklist); APKs and app data are not copied.

**Tests** (no phone needed):

```bash
python -m unittest discover -s tests
```

## 🧱 Project structure

```
mofixtool/
  config.py              # paths, thresholds, tool binaries
  core/
    shell.py             # subprocess helper (list args, no shell injection)
    adb.py fastboot.py   # official-tool wrappers (parsed output)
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
    faults.py            # software fault detection (bootloop/panic/crash/full) + repair runner
    firmware.py          # library, SHA-256, pre-flight, flasher
    reset.py             # consented reset + FRP detection (no bypass)
    screenlock.py        # forgotten screen lock: owner-first recovery plan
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

## 🐍 What "100% Python" means

All the logic — parsing, the job state machine, pre-flight checks, consent, the database and the reports — is Python. It talks to the phone through the official `adb` / `fastboot` / `heimdall` tools (via subprocess), which is the supported way to communicate with Android and the same approach well-known repair tools use.

## 🗺️ Roadmap

- [ ] Test the helper app on real phones (Samsung / Tecno / Xiaomi) and ship a release APK signed with the shop's key
- [ ] iOS support (`pymobiledevice3`) for detection and backup

## 🤝 Contributing

Issues and pull requests are welcome! If you run a repair shop, feedback on real devices is especially valuable.

## 📄 License

[MIT](LICENSE) — free to use, modify and share. Please keep the copyright notice.

## 👤 Author

**Mohammed Ahmed Hassan** — Vibe Coding Engineer from Somalia<br>
🌐 [mohammeddeeq.github.io](https://mohammeddeeq.github.io) · 𝕏 [@MHMQ001](https://x.com/MHMQ001) · 💼 [LinkedIn](https://www.linkedin.com/in/mohamed-dubbe-664454181)

<div align="center">

**⭐ Star the repo if you like it!**

</div>
