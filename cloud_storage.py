"""Persistent JSON storage, deduplication, and analytics for the cloud auto-applier."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
SEED_DATA_FILE = BASE_DIR / "data" / "applications.json"
PROFILE_FILE = BASE_DIR / "profile.json"
ASSETS_DIR = BASE_DIR / "assets"

ADD_TZ = timezone(timedelta(hours=3))

VALID_TIERS = ("ethiopia", "africa_remote", "global_remote")
VALID_MODES = ("hybrid", "onsite", "remote")
VALID_CHANNELS = ("email", "web", "both")
VALID_STATUSES = (
    "drafted",
    "web_todo",
    "applied",
    "replied",
    "interview",
    "ignored",
    "rejected",
)

_LOCK = threading.RLock()


def now_iso() -> str:
    """Return current Africa/Addis_Ababa ISO-8601 timestamp."""
    return datetime.now(ADD_TZ).isoformat(timespec="seconds")


def get_data_dir() -> Path:
    """Return persistent data directory (uses DATA_DIR env var when mounted on Railway)."""
    custom = os.environ.get("DATA_DIR", "").strip()
    if custom:
        return Path(custom)
    return BASE_DIR / "data"


def get_data_file() -> Path:
    return get_data_dir() / "applications.json"


def get_drafts_dir() -> Path:
    return get_data_dir() / "drafts"


def normalize(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def load_profile() -> dict[str, Any]:
    if not PROFILE_FILE.exists():
        return {}
    return json.loads(PROFILE_FILE.read_text(encoding="utf-8"))


def ensure_seeded() -> Path:
    """Seed persistent DATA_DIR/applications.json from bundled data if missing."""
    with _LOCK:
        data_file = get_data_file()
        data_file.parent.mkdir(parents=True, exist_ok=True)
        get_drafts_dir().mkdir(parents=True, exist_ok=True)
        if not data_file.exists():
            if SEED_DATA_FILE.exists() and SEED_DATA_FILE.resolve() != data_file.resolve():
                shutil.copy2(SEED_DATA_FILE, data_file)
            else:
                default = {
                    "updated_at": now_iso(),
                    "ignored_after_days": 10,
                    "applications": [],
                    "run_logs": [],
                }
                data_file.write_text(json.dumps(default, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return data_file


def load_data() -> dict[str, Any]:
    with _LOCK:
        data_file = ensure_seeded()
        return json.loads(data_file.read_text(encoding="utf-8"))


def save_data(data: dict[str, Any]) -> None:
    with _LOCK:
        data_file = ensure_seeded()
        tmp = data_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(data_file)


def refresh_statuses(data: dict[str, Any]) -> dict[str, Any]:
    """Auto-mark applied items with no reply after ignored_after_days as ignored."""
    threshold_days = int(data.get("ignored_after_days", 10))
    now = datetime.now(ADD_TZ)
    for app in data.get("applications", []):
        if app.get("status") == "applied":
            applied_raw = app.get("applied_at") or app.get("created_at")
            if applied_raw:
                try:
                    applied_dt = datetime.fromisoformat(applied_raw)
                    if applied_dt.tzinfo is None:
                        applied_dt = applied_dt.replace(tzinfo=ADD_TZ)
                    if (now - applied_dt).days >= threshold_days:
                        app["status"] = "ignored"
                        app["updated_at"] = now_iso()
                except ValueError:
                    pass
    data["updated_at"] = now_iso()
    return data


def compute_stats(data: dict[str, Any]) -> dict[str, Any]:
    apps = data.get("applications", [])
    by_status = {s: 0 for s in VALID_STATUSES}
    by_tier = {t: 0 for t in VALID_TIERS}
    by_channel = {c: 0 for c in VALID_CHANNELS}

    for app in apps:
        st = app.get("status", "drafted")
        if st in by_status:
            by_status[st] += 1
        tr = app.get("tier", "ethiopia")
        if tr in by_tier:
            by_tier[tr] += 1
        ch = app.get("channel", "email")
        if ch in by_channel:
            by_channel[ch] += 1

    submitted = (
        by_status["applied"]
        + by_status["replied"]
        + by_status["interview"]
        + by_status["ignored"]
        + by_status["rejected"]
    )
    responded = by_status["replied"] + by_status["interview"] + by_status["rejected"]
    response_rate = round((responded / submitted) * 100, 1) if submitted else 0.0

    return {
        "total": len(apps),
        "submitted": submitted,
        "responded": responded,
        "response_rate_pct": response_rate,
        "by_status": by_status,
        "by_tier": by_tier,
        "by_channel": by_channel,
        "total_runs": len(data.get("run_logs", [])),
        "updated_at": data.get("updated_at"),
    }


def record_exists(
    data: dict[str, Any],
    company: str = "",
    contact_email: str = "",
    apply_url: str = "",
) -> bool:
    norm_co = normalize(company)
    norm_email = normalize(contact_email)
    norm_url = normalize(apply_url).rstrip("/")
    for app in data.get("applications", []):
        if norm_co and normalize(app.get("company")) == norm_co:
            return True
        if norm_email and normalize(app.get("contact_email")) == norm_email:
            return True
        if norm_url and normalize(app.get("apply_url")).rstrip("/") == norm_url:
            return True
    return False


def add_application(
    company: str,
    role: str,
    tier: str,
    work_mode: str,
    channel: str,
    status: str = "drafted",
    contact_email: str = "",
    recruiter: str = "",
    apply_url: str = "",
    notes: str = "",
    message_id: str = "",
) -> tuple[bool, dict[str, Any]]:
    """Add a new application if not already tracked. Returns (created, record)."""
    with _LOCK:
        data = load_data()
        apps = data.setdefault("applications", [])
        if record_exists(data, company=company, contact_email=contact_email, apply_url=apply_url):
            return False, {}

        next_id = f"APP-{len(apps) + 1:04d}"
        ts = now_iso()
        record = {
            "id": next_id,
            "company": company.strip(),
            "role": role.strip(),
            "tier": tier if tier in VALID_TIERS else "global_remote",
            "work_mode": work_mode if work_mode in VALID_MODES else "remote",
            "channel": channel if channel in VALID_CHANNELS else "web",
            "status": status if status in VALID_STATUSES else "drafted",
            "contact_email": contact_email.strip(),
            "recruiter": recruiter.strip(),
            "apply_url": apply_url.strip(),
            "gmail_thread_id": message_id.strip(),
            "gmail_draft_id": "",
            "notes": notes.strip(),
            "reply_summary": "",
            "created_at": ts,
            "applied_at": ts if status == "applied" else "",
            "updated_at": ts,
        }
        apps.append(record)
        refresh_statuses(data)
        save_data(data)
        return True, record


def update_application(
    app_id: str,
    status: str | None = None,
    reply_summary: str | None = None,
    notes: str | None = None,
    gmail_thread_id: str | None = None,
) -> dict[str, Any] | None:
    with _LOCK:
        data = load_data()
        target = next((a for a in data.get("applications", []) if a.get("id") == app_id), None)
        if not target:
            return None
        if status and status in VALID_STATUSES:
            target["status"] = status
            if status == "applied" and not target.get("applied_at"):
                target["applied_at"] = now_iso()
        if reply_summary is not None:
            target["reply_summary"] = reply_summary
        if notes is not None:
            target["notes"] = notes
        if gmail_thread_id is not None:
            target["gmail_thread_id"] = gmail_thread_id
        target["updated_at"] = now_iso()
        refresh_statuses(data)
        save_data(data)
        return target


def append_run_log(
    ethiopia_found: int,
    africa_found: int,
    global_found: int,
    emails_sent: int,
    drafts_created: int,
    web_logged: int,
    replies_found: int,
    summary: str,
) -> dict[str, Any]:
    with _LOCK:
        data = load_data()
        entry = {
            "timestamp": now_iso(),
            "ethiopia_found": ethiopia_found,
            "africa_found": africa_found,
            "global_found": global_found,
            "drafts_created": drafts_created,
            "emails_sent": emails_sent,
            "web_logged": web_logged,
            "replies_found": replies_found,
            "summary": summary,
        }
        data.setdefault("run_logs", []).append(entry)
        refresh_statuses(data)
        save_data(data)
        return entry
