"""Encrypted customer backup (before any risky job) + restore + auto-expiry.

What is saved from an Android device (adb, booted + authorized):
  * media      — `adb pull` of /sdcard/DCIM, /sdcard/Download, /sdcard/Pictures
  * contacts   — `content query` on the contacts provider, as JSON
  * apps       — `pm list packages` (all + third-party), as JSON. This is a
                 reinstall checklist only; APKs and app data are not copied.

Layout:  backups_dir/<serial>/<timestamp>/
    metadata.json   plaintext: time, serial, ticket, key id, sha256 of every blob
    data/0000.bin   one encrypted blob per file
    manifest.bin    encrypted: blob -> original path, size, plaintext sha256

Encryption: AES-256-GCM, chunked (4 MiB) so large videos never sit in memory.
Each chunk has a fresh 96-bit nonce and its associated data binds it to
(ticket, serial, blob, chunk index, final flag), so chunks cannot be moved
between files or backups, reordered or truncated without detection.

Key: one random 256-bit key per ticket, stored in config.keys_dir (not next
to the backups). Deleting that key (auto-expiry does this once a ticket has
no backups left) makes the ticket's backups permanently unreadable.

Plaintext only exists in the `.staging` folder while pulling; it is removed
as soon as the files are encrypted.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import struct
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import BinaryIO, Optional

from ..config import Config, CONFIG
from ..core.adb import Adb
from ..core.device import Device, Mode
from ..core.jobs import Job, State
from ..core.logbus import LogBus


def _aesgcm():
    """Import AES-GCM lazily, so importing this module (e.g. the GUI loading)
    never pulls in cryptography's compiled backend until a backup actually
    runs. Keeps startup light and packaging simpler."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM


def _invalid_tag():
    from cryptography.exceptions import InvalidTag
    return InvalidTag

FORMAT = "mofix-backup/1"
MAGIC = b"MFXB1\n"
CHUNK = 4 << 20
_NONCE = 12

MEDIA_DIRS = ("DCIM", "Download", "Pictures")
CONTACTS_URI = "content://com.android.contacts/data/phones"
CONTACTS_FIELDS = ("display_name", "data1")    # data1 = phone number


class BackupError(RuntimeError):
    pass


# --- results ---
@dataclass
class BackupItem:
    name: str            # "DCIM", "contacts", "apps" ...
    kind: str            # "media" | "contacts" | "apps"
    ok: bool
    files: int = 0
    bytes: int = 0
    detail: str = ""


@dataclass
class BackupResult:
    ok: bool
    path: Optional[Path] = None
    items: list[BackupItem] = field(default_factory=list)
    error: str = ""

    @property
    def total_bytes(self) -> int:
        return sum(i.bytes for i in self.items)


@dataclass
class RestoreResult:
    ok: bool
    out_dir: Optional[Path] = None
    files: int = 0
    pushed: list[str] = field(default_factory=list)   # media dirs pushed back
    contacts: list[dict] = field(default_factory=list)
    apps: list[str] = field(default_factory=list)     # reinstall checklist
    error: str = ""


@dataclass
class BackupInfo:
    path: Path
    serial: str
    ticket_id: str
    created: float
    total_bytes: int

    def age_days(self, now: float | None = None) -> float:
        return ((now or time.time()) - self.created) / 86400


# --- keys ---
def _safe(name: str) -> str:
    """Filesystem-safe form of a serial / ticket id (e.g. '192.168.1.5:5555')."""
    return re.sub(r"[^\w.-]", "_", name) or "_"


def key_id(key: bytes) -> str:
    return hashlib.sha256(b"mofix-key-id" + key).hexdigest()[:16]


class KeyStore:
    """One random AES-256 key per ticket, kept outside the backups folder."""

    def __init__(self, keys_dir: Path) -> None:
        self.dir = keys_dir
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, ticket_id: str) -> Path:
        return self.dir / f"{_safe(ticket_id)}.key"

    def get(self, ticket_id: str) -> Optional[bytes]:
        p = self._path(ticket_id)
        return p.read_bytes() if p.exists() else None

    def get_or_create(self, ticket_id: str) -> bytes:
        key = self.get(ticket_id)
        if key is not None:
            return key
        key = _aesgcm().generate_key(bit_length=256)
        fd = os.open(self._path(ticket_id), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(key)
        return key

    def delete(self, ticket_id: str) -> bool:
        p = self._path(ticket_id)
        if p.exists():
            p.unlink()
            return True
        return False


# --- chunked AES-GCM ---
def _aad(ctx: str, index: int, final: bool) -> bytes:
    return f"{FORMAT}|{ctx}|{index}|{int(final)}".encode()


def encrypt_stream(src: BinaryIO, dst: BinaryIO, key: bytes, ctx: str) -> str:
    """Encrypt src into dst. Returns sha256 of the plaintext."""
    gcm = _aesgcm()(key)
    digest = hashlib.sha256()
    dst.write(MAGIC)
    index = 0
    chunk = src.read(CHUNK)
    while True:
        nxt = src.read(CHUNK)
        final = not nxt
        digest.update(chunk)
        nonce = secrets.token_bytes(_NONCE)
        ct = gcm.encrypt(nonce, chunk, _aad(ctx, index, final))
        dst.write(nonce + struct.pack(">I", len(ct)) + ct)
        if final:
            return digest.hexdigest()
        chunk, index = nxt, index + 1


def decrypt_stream(src: BinaryIO, dst: BinaryIO, key: bytes, ctx: str) -> str:
    """Decrypt src into dst. Raises BackupError on any tampering / wrong key.
    Returns sha256 of the plaintext."""
    if src.read(len(MAGIC)) != MAGIC:
        raise BackupError("Faylku ma aha backup Mofixtool (magic khaldan).")
    gcm = _aesgcm()(key)
    digest = hashlib.sha256()
    index = 0
    head = src.read(_NONCE + 4)
    while head:
        if len(head) != _NONCE + 4:
            raise BackupError("Backup-ku waa go'an yahay (header).")
        nonce, (size,) = head[:_NONCE], struct.unpack(">I", head[_NONCE:])
        ct = src.read(size)
        if len(ct) != size:
            raise BackupError("Backup-ku waa go'an yahay (chunk).")
        head = src.read(_NONCE + 4)
        final = not head
        try:
            pt = gcm.decrypt(nonce, ct, _aad(ctx, index, final))
        except _invalid_tag():
            raise BackupError("Furaha waa khalad ama backup-ka waa la beddelay "
                              f"(chunk {index}).") from None
        digest.update(pt)
        dst.write(pt)
        index += 1
    if index == 0:
        raise BackupError("Backup-ku waa madhan yahay.")
    return digest.hexdigest()


def encrypt_file(src: Path, dst: Path, key: bytes, ctx: str) -> str:
    with src.open("rb") as fi, dst.open("wb") as fo:
        return encrypt_stream(fi, fo, key, ctx)


def decrypt_file(src: Path, dst: Path, key: bytes, ctx: str) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as fi, dst.open("wb") as fo:
        return decrypt_stream(fi, fo, key, ctx)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _ctx(ticket_id: str, serial: str, blob: str) -> str:
    return f"{ticket_id}|{serial}|{blob}"


# --- parsing device output ---
def parse_content_rows(text: str, fields: tuple[str, ...]) -> list[dict[str, str]]:
    """Parse `content query` output ("Row: 0 a=x, b=y") for known projection
    fields. Values may themselves contain ', ', so split on the field names."""
    pattern = re.compile(", ".join(rf"{re.escape(f)}=(.*?)" for f in fields) + r"$")
    rows: list[dict[str, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("Row:"):
            continue
        body = line.split(" ", 2)[2] if line.count(" ") >= 2 else ""
        m = pattern.match(body)
        if m:
            rows.append({f: ("" if v == "NULL" else v) for f, v in zip(fields, m.groups())})
    return rows


def parse_packages(text: str) -> list[str]:
    return sorted(line.split(":", 1)[1].strip() for line in text.splitlines()
                  if line.startswith("package:"))


# --- the manager ---
class BackupManager:
    def __init__(self, cfg: Config = CONFIG, adb: Adb | None = None,
                 log: LogBus | None = None) -> None:
        self.cfg = cfg
        self.adb = adb or Adb(cfg)
        self.log = log
        self.keys = KeyStore(cfg.keys_dir)

    def _log(self, level: str, msg: str, job_id: str | None) -> None:
        if self.log:
            self.log.emit(level, msg, job_id)

    # --- create ---
    def create(self, device: Device, ticket_id: str, job: Job | None = None,
               media_dirs: tuple[str, ...] = MEDIA_DIRS) -> BackupResult:
        """Pull, encrypt and store a backup.

        With a `job` (a flash/reset job in PREFLIGHT), it moves to BACKUP and
        stays there on success so the caller can continue to EXECUTING; on
        failure the job is failed and the risky step must not run.
        """
        job_id = job.id if job else None
        if job is not None:
            job.transition(State.BACKUP, f"backup · {ticket_id}")

        def fail(msg: str, path: Path | None = None) -> BackupResult:
            self._log("ERROR", f"backup fashilmay: {msg}", job_id)
            if job is not None:
                job.fail(f"backup: {msg}")
            return BackupResult(False, path, error=msg)

        if not ticket_id:
            return fail("Tikidh ayaa loo baahan yahay (furaha waxaa lagu xiraa tikidhka).")
        if device.mode != Mode.NORMAL:
            return fail(f"Qalabku waa inuu booted yahay oo ADB la oggolaaday "
                        f"({device.mode.value}).")

        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        base = self.cfg.backups_dir / _safe(device.serial)
        dest, n = base / stamp, 1
        while dest.exists():                  # two backups in the same second
            n += 1
            dest = base / f"{stamp}-{n}"
        staging = dest / ".staging"
        staging.mkdir(parents=True)
        self._log("JOB", f"backup bilaabay → {dest}", job_id)

        try:
            items = self._pull(device, staging, media_dirs, job_id)
            if not any(i.ok for i in items):
                shutil.rmtree(dest, ignore_errors=True)
                return fail("Wax xog ah lama soo saari karin.")
            self.seal(staging, dest, device, ticket_id, items, job_id)
        except Exception as exc:
            shutil.rmtree(dest, ignore_errors=True)
            return fail(str(exc))
        finally:
            shutil.rmtree(staging, ignore_errors=True)

        res = BackupResult(True, dest, items)
        self._log("JOB", f"backup dhammaaday · {len(items)} qayb · "
                         f"{res.total_bytes / 1e6:.1f} MB", job_id)
        if job is not None:
            job.data["backup"] = str(dest)
        return res

    def _pull(self, device: Device, staging: Path, media_dirs: tuple[str, ...],
              job_id: str | None) -> list[BackupItem]:
        serial = device.serial
        items: list[BackupItem] = []

        media_root = staging / "media"
        media_root.mkdir()
        for name in media_dirs:
            res = self.adb.pull(serial, f"/sdcard/{name}", str(media_root))
            local = media_root / name
            files = [p for p in local.rglob("*") if p.is_file()] if local.exists() else []
            item = BackupItem(name, "media", res.ok, len(files),
                              sum(p.stat().st_size for p in files),
                              "" if res.ok else (res.stderr or "pull fashilmay"))
            items.append(item)
            self._log("ADB" if item.ok else "WARN",
                      f"pull /sdcard/{name}: {item.files} fayl" if item.ok
                      else f"pull /sdcard/{name}: {item.detail}", job_id)

        res = self.adb.shell(serial, "content", "query", "--uri", CONTACTS_URI,
                             "--projection", ":".join(CONTACTS_FIELDS))
        contacts = parse_content_rows(res.stdout, CONTACTS_FIELDS) if res.ok else []
        data = [{"name": c["display_name"], "number": c["data1"]} for c in contacts]
        path = staging / "contacts.json"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
        items.append(BackupItem("contacts", "contacts", res.ok, 1, path.stat().st_size,
                                f"{len(data)} xiriir" if res.ok else res.stderr))
        self._log("ADB" if res.ok else "WARN", f"xiriirro: {len(data)}", job_id)

        all_pk = self.adb.shell(serial, "pm", "list", "packages")
        user_pk = self.adb.shell(serial, "pm", "list", "packages", "-3")
        apps = {"all": parse_packages(all_pk.stdout) if all_pk.ok else [],
                "third_party": parse_packages(user_pk.stdout) if user_pk.ok else []}
        path = staging / "apps.json"
        path.write_text(json.dumps(apps, indent=2), "utf-8")
        items.append(BackupItem("apps", "apps", all_pk.ok, 1, path.stat().st_size,
                                f"{len(apps['third_party'])} app (user)" if all_pk.ok
                                else all_pk.stderr))
        self._log("ADB" if all_pk.ok else "WARN",
                  f"apps: {len(apps['all'])} / user {len(apps['third_party'])}", job_id)
        return items

    def seal(self, staging: Path, dest: Path, device: Device, ticket_id: str,
             items: list[BackupItem], job_id: str | None = None) -> dict:
        """Encrypt every file under `staging` into `dest` and write metadata.
        Separate from the adb part so it can be tested without a phone."""
        key = self.keys.get_or_create(ticket_id)
        data_dir = dest / "data"
        data_dir.mkdir(parents=True, exist_ok=True)

        manifest: list[dict] = []
        blobs: dict[str, str] = {}
        files = sorted(p for p in staging.rglob("*") if p.is_file())
        for n, src in enumerate(files):
            blob = f"data/{n:05d}.bin"
            plain_sha = encrypt_file(src, dest / blob, key,
                                     _ctx(ticket_id, device.serial, blob))
            manifest.append({"blob": blob, "path": src.relative_to(staging).as_posix(),
                             "size": src.stat().st_size, "sha256": plain_sha})
            blobs[blob] = sha256_file(dest / blob)
            src.unlink()        # drop the plaintext as soon as it is sealed

        man_bytes = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
        man_path = dest / "manifest.bin"
        with man_path.open("wb") as fo:
            encrypt_stream(io.BytesIO(man_bytes), fo, key,
                           _ctx(ticket_id, device.serial, "manifest.bin"))
        blobs["manifest.bin"] = sha256_file(man_path)

        meta = {
            "format": FORMAT,
            "created": time.time(),
            "created_iso": _dt.datetime.now().isoformat(timespec="seconds"),
            "serial": device.serial,
            "device": device.label,
            "ticket_id": ticket_id,
            "key_id": key_id(key),
            "cipher": "AES-256-GCM, 4 MiB chunks",
            "files": len(manifest),
            "total_bytes": sum(m["size"] for m in manifest),
            "items": [asdict(i) for i in items],
            "sha256": blobs,               # encrypted blob -> sha256 (integrity)
        }
        (dest / "metadata.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False), "utf-8")
        self._log("INFO", f"encrypt · {len(manifest)} fayl · key {meta['key_id']}", job_id)
        return meta

    # --- inspect ---
    @staticmethod
    def read_metadata(path: Path) -> dict:
        meta_path = path / "metadata.json"
        if not meta_path.exists():
            raise BackupError(f"metadata.json lama helin: {path}")
        meta = json.loads(meta_path.read_text("utf-8"))
        if meta.get("format") != FORMAT:
            raise BackupError(f"Nooc backup aan la aqoon: {meta.get('format')}")
        return meta

    def list_backups(self, serial: str | None = None) -> list[BackupInfo]:
        root = self.cfg.backups_dir
        dirs = [root / _safe(serial)] if serial else [d for d in root.iterdir() if d.is_dir()]
        out: list[BackupInfo] = []
        for d in dirs:
            for b in sorted(d.glob("*/metadata.json")) if d.exists() else []:
                try:
                    m = json.loads(b.read_text("utf-8"))
                    out.append(BackupInfo(b.parent, m["serial"], m["ticket_id"],
                                          m["created"], m.get("total_bytes", 0)))
                except (ValueError, KeyError):
                    continue
        return sorted(out, key=lambda i: i.created, reverse=True)

    # --- restore ---
    def restore(self, path: Path, ticket_id: str, out_dir: Path,
                device: Device | None = None, push_media: bool = False,
                job_id: str | None = None) -> RestoreResult:
        """Decrypt a backup into out_dir (verifying every sha256). With
        push_media and a booted device, media folders are pushed back to
        /sdcard. Contacts and the app list are returned for the technician."""
        try:
            meta = self.read_metadata(path)
            if meta["ticket_id"] != ticket_id:
                raise BackupError("Backup-kan tikidh kale ayuu leeyahay.")
            key = self.keys.get(ticket_id)
            if key is None:
                raise BackupError("Furaha tikidhkan lama helin (waa dhacay ama "
                                  "waa la tirtiray).")
            if key_id(key) != meta["key_id"]:
                raise BackupError("Furaha tikidhka iskuma mid aha kan backup-ka.")
            for blob, expected in meta["sha256"].items():
                if sha256_file(path / blob) != expected:
                    raise BackupError(f"Checksum khalad: {blob}")

            serial = meta["serial"]
            buf = io.BytesIO()
            with (path / "manifest.bin").open("rb") as fi:
                decrypt_stream(fi, buf, key, _ctx(ticket_id, serial, "manifest.bin"))
            manifest = json.loads(buf.getvalue().decode("utf-8"))

            out_dir = out_dir.resolve()
            for entry in manifest:
                target = (out_dir / entry["path"]).resolve()
                if out_dir not in target.parents:
                    raise BackupError(f"Waddo aan ammaan ahayn: {entry['path']}")
                sha = decrypt_file(path / entry["blob"], target, key,
                                   _ctx(ticket_id, serial, entry["blob"]))
                if sha != entry["sha256"]:
                    raise BackupError(f"sha256 iskuma mid aha: {entry['path']}")
            self._log("JOB", f"restore · {len(manifest)} fayl → {out_dir}", job_id)

            res = RestoreResult(True, out_dir, len(manifest))
            contacts = out_dir / "contacts.json"
            if contacts.exists():
                res.contacts = json.loads(contacts.read_text("utf-8"))
            apps = out_dir / "apps.json"
            if apps.exists():
                res.apps = json.loads(apps.read_text("utf-8")).get("third_party", [])

            if push_media:
                res.pushed = self._push_media(device, out_dir / "media", job_id)
            return res
        except (BackupError, OSError, ValueError, KeyError) as exc:
            self._log("ERROR", f"restore fashilmay: {exc}", job_id)
            return RestoreResult(False, error=str(exc))

    def _push_media(self, device: Device | None, media: Path,
                    job_id: str | None) -> list[str]:
        if device is None or device.mode != Mode.NORMAL:
            raise BackupError("Push: qalabku waa inuu booted yahay oo ADB la oggolaaday.")
        pushed: list[str] = []
        for d in sorted(p for p in media.iterdir() if p.is_dir()) if media.exists() else []:
            res = self.adb.push(device.serial, str(d), "/sdcard/")
            self._log("ADB" if res.ok else "WARN",
                      f"push {d.name} → /sdcard/: {'OK' if res.ok else res.stderr}", job_id)
            if res.ok:
                pushed.append(d.name)
        return pushed

    # --- auto-expiry ---
    def purge_expired(self, now: float | None = None) -> list[Path]:
        """Delete backups older than cfg.backup_retention_days, plus abandoned
        partial backups. A ticket key is shredded once none of its backups
        remain. Returns the deleted backup folders."""
        now = now or time.time()
        limit = self.cfg.backup_retention_days * 86400
        removed: list[Path] = []
        expired_tickets: set[str] = set()
        root = self.cfg.backups_dir
        for b in [p for d in root.iterdir() if d.is_dir() for p in d.iterdir() if p.is_dir()]:
            try:
                meta = json.loads((b / "metadata.json").read_text("utf-8"))
                created, ticket = meta["created"], meta["ticket_id"]
                expired = now - created > limit
            except (OSError, ValueError, KeyError):
                # no/invalid metadata: an interrupted backup — drop after a day
                ticket, expired = None, now - b.stat().st_mtime > 86400
            if expired:
                shutil.rmtree(b, ignore_errors=True)
                removed.append(b)
                if ticket:
                    expired_tickets.add(ticket)
                self._log("INFO", f"backup dhacay waa la tirtiray · {b.parent.name}/{b.name}", None)
        for d in [d for d in root.iterdir() if d.is_dir() and not any(d.iterdir())]:
            d.rmdir()

        # Shred keys only for tickets that just lost their last backup, so a
        # backup being written right now never loses its key.
        live = {i.ticket_id for i in self.list_backups()}
        for ticket in expired_tickets - live:
            if self.keys.delete(ticket):
                self._log("INFO", f"furaha tikidhka waa la tirtiray · {ticket}", None)
        return removed
