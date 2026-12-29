"""Gmail SMTP auto-sender & IMAP reply tracker for 24/7 unattended operation."""

from __future__ import annotations

import email
import imaplib
import logging
import os
import smtplib
import time
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr
from pathlib import Path
from typing import Any

import requests

from cloud_storage import (
    ASSETS_DIR,
    get_drafts_dir,
    load_data,
    load_profile,
    update_application,
)

ADD_TZ = timezone(timedelta(hours=3))

logger = logging.getLogger("internship.mailer")

INTERVIEW_WORDS = ("interview", "schedule", "calendly", "google meet", "zoom", "technical assessment", "coding test", "shortlisted")
REJECT_WORDS = ("unfortunately", "not selected", "regret to inform", "moved forward with other", "other candidates", "position has been filled")


def get_smtp_config() -> tuple[str, str]:
    user = os.environ.get("GMAIL_USER", "").strip()
    password = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    return user, password


def is_mailer_configured() -> bool:
    user, password = get_smtp_config()
    return bool(user and password)


def is_email_domain_valid(email_addr: str) -> bool:
    """Verify recipient domain has DNS MX or A records via DoH (fail-open on network errors)."""
    if "@" not in email_addr:
        return False
    domain = email_addr.split("@", 1)[1].strip().lower()
    if not domain or "." not in domain:
        return False
    try:
        for rtype in ("MX", "A"):
            r = requests.get(
                "https://dns.google/resolve",
                params={"name": domain, "type": rtype},
                timeout=4,
            )
            if r.status_code == 200:
                payload = r.json()
                if payload.get("Status") == 3:
                    return False
                if payload.get("Answer"):
                    return True
        return False
    except Exception:
        return True


def _slug(text: str) -> str:
    clean = "".join(ch.lower() if ch.isalnum() else "_" for ch in text)
    return "_".join(part for part in clean.split("_") if part)[:50] or "company"


def count_sent_today(data: dict[str, Any]) -> int:
    """Return how many applications were marked applied today in Africa/Addis_Ababa time."""
    today_str = datetime.now(ADD_TZ).strftime("%Y-%m-%d")
    count = 0
    for app in data.get("applications", []):
        applied_at = (app.get("applied_at") or "").strip()
        if applied_at.startswith(today_str) and app.get("status") in (
            "applied",
            "replied",
            "interview",
            "ignored",
            "rejected",
        ):
            count += 1
    return count


def compose_cover_letter(company: str, role: str, tier: str, work_mode: str, profile: dict[str, Any]) -> tuple[str, str]:
    """Return (subject, body_text) using the candidate's latest Relay + Birre internship template."""
    c = profile.get("candidate", {})
    name = c.get("name", "Naol Samuel Tesfaye")
    phone = c.get("phone", "+251 991 172 294")
    if not phone.startswith("+"):
        phone = f"+251 {phone.lstrip('0')}"
    github = c.get("github", "https://github.com/naolsamuel")
    commitment = c.get("commitment", "six-month unpaid internship")

    subject = f"Application for Full Stack / Front-End Developer Intern - {name}"
    if "pezesha" in company.lower():
        subject = f"REF 2026/SOFTWARE INTERN - {name}"

    body = (
        f"Dear Hiring Team,\n\n"
        f"I noticed your team is actively looking for engineering talent and wanted to reach out regarding a Full Stack / Front-End Developer internship opportunity.\n\n"
        f"I am a Computer Science student at Unity University in Addis Ababa with hands-on experience building and deploying responsive web applications using HTML5, CSS3, and JavaScript (ES6+). "
        f"Most recently, I built Relay (https://relaypm.vercel.app), a real-time collaborative project management workspace featuring drag-and-drop Kanban boards, private team workspaces, REST API integration, and live Socket.IO updates. "
        f"I also built Birre, a browser-based expense tracker with custom spending summaries and persistent localStorage data handling.\n\n"
        f"I am willing to commit to a {commitment}, contribute to real projects, and grow through hands-on experience alongside your senior developers. "
        f"I would also appreciate an internship completion certificate upon successfully completing the training period.\n\n"
        f"I have attached my resume (Naol_Samuel_Resume.pdf) for your review, and you can also view my code on GitHub at {github}.\n\n"
        f"Thank you for your time and consideration.\n\n"
        f"Best regards,\n"
        f"{name}\n"
        f"{phone}\n"
    )
    return subject, body


def save_local_draft(company: str, body: str) -> Path:
    draft_path = get_drafts_dir() / f"{_slug(company)}.md"
    draft_path.write_text(body, encoding="utf-8")
    return draft_path


def send_application_email(
    to_email: str,
    subject: str,
    body_text: str,
) -> str:
    """Send email via Gmail SMTP SSL with resume + Birre screenshots attached. Returns Message-ID."""
    user, app_password = get_smtp_config()
    if not user or not app_password:
        raise RuntimeError("GMAIL_USER and GMAIL_APP_PASSWORD must be configured to send emails.")

    if not is_email_domain_valid(to_email):
        raise ValueError(f"Recipient domain unreachable: {to_email}")

    msg = EmailMessage()
    msg["From"] = f"Naol Samuel <{user}>"
    msg["To"] = to_email
    msg["Reply-To"] = user
    msg["Subject"] = subject
    message_id = make_msgid(domain="gmail.com")
    msg["Message-ID"] = message_id
    msg.set_content(body_text)

    attachments = [
        (ASSETS_DIR / "Naol_Samuel_Resume.pdf", "application", "pdf"),
    ]
    for path, maintype, subtype in attachments:
        if path.exists():
            msg.add_attachment(
                path.read_bytes(),
                maintype=maintype,
                subtype=subtype,
                filename=path.name,
            )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(user, app_password)
        smtp.send_message(msg)

    return message_id


def send_pending_drafts(max_per_batch: int = 1, delay_seconds: float = 4.0) -> dict[str, Any]:
    """Send up to max_per_batch valid queued `drafted` applications using the latest CV and Relay template."""
    if not is_mailer_configured():
        return {"sent": 0, "failed": 0, "skipped": "SMTP not configured"}
    if max_per_batch <= 0:
        return {"sent": 0, "failed": 0, "skipped": "daily limit reached"}

    profile = load_profile()
    data = load_data()
    # Prioritize Tier 1 (ethiopia) -> Tier 2 (africa_remote) -> Tier 3 (global_remote)
    tier_rank = {"ethiopia": 0, "africa_remote": 1, "global_remote": 2}
    drafted = [
        a for a in data.get("applications", [])
        if a.get("status") == "drafted" and a.get("contact_email")
    ]
    drafted.sort(key=lambda a: (tier_rank.get(a.get("tier", "global_remote"), 2), a.get("id", "")))

    sent = 0
    failed = 0
    sent_companies: list[str] = []
    for app in drafted:
        if sent >= max_per_batch:
            break
        company = app["company"]
        role = app["role"]
        tier = app.get("tier", "ethiopia")
        work_mode = app.get("work_mode", "remote")
        to_email = app["contact_email"]

        # Always compose with the latest Relay + Birre + updated CV template
        subject, body = compose_cover_letter(company, role, tier, work_mode, profile)
        save_local_draft(company, body)

        if not is_email_domain_valid(to_email):
            fallback_status = "web_todo" if app.get("apply_url") else "rejected"
            update_application(
                app["id"],
                status=fallback_status,
                reply_summary=f"Skipped send: {to_email} domain not found",
            )
            failed += 1
            continue

        try:
            msg_id = send_application_email(to_email, subject, body)
            update_application(
                app["id"],
                status="applied",
                gmail_thread_id=msg_id,
                notes=f"{app.get('notes', '')} [Auto-sent via SMTP]".strip(),
            )
            sent += 1
            sent_companies.append(f"{company} ({to_email})")
            if sent < max_per_batch:
                time.sleep(delay_seconds)
        except Exception as exc:
            logger.error("Failed sending to %s (%s): %s", company, to_email, exc)
            failed += 1

    return {"sent": sent, "failed": failed, "sent_companies": sent_companies}


def _decode_str(raw: str | None) -> str:
    if not raw:
        return ""
    parts = decode_header(raw)
    out: list[str] = []
    for val, enc in parts:
        if isinstance(val, bytes):
            out.append(val.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(val))
    return "".join(out)


def _extract_body_snippet(msg: email.message.Message) -> str:
    text = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    break
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return " ".join(text.split())[:220]


def sync_inbox_replies() -> dict[str, int]:
    """Check Gmail Sent + Inbox via IMAP to promote sent drafts and detect replies."""
    user, app_password = get_smtp_config()
    if not user or not app_password:
        return {"promoted": 0, "replies": 0}

    data = load_data()
    apps = data.get("applications", [])
    promoted = 0
    replies = 0

    try:
        with imaplib.IMAP4_SSL("imap.gmail.com", 993) as imap:
            imap.login(user, app_password)

            # 1. Check Sent Mail for drafted apps that were sent manually
            for sent_box in ('"[Gmail]/Sent Mail"', '"[Gmail]/Sent"'):
                typ, _ = imap.select(sent_box, readonly=True)
                if typ == "OK":
                    for app in apps:
                        if app.get("status") == "drafted" and app.get("contact_email"):
                            status, nums = imap.search(None, f'TO "{app["contact_email"]}"')
                            if status == "OK" and nums and nums[0].split():
                                update_application(app["id"], status="applied")
                                promoted += 1
                    break

            # 2. Reload apps after Sent Mail promotion, then check INBOX for bounces & replies
            apps = load_data().get("applications", [])
            typ, _ = imap.select("INBOX", readonly=False)
            if typ == "OK":
                bounced_emails: set[str] = set()
                bounce_uids_to_trash: list[bytes] = []
                for bounce_sender in ("mailer-daemon", "postmaster"):
                    b_status, b_nums = imap.search(None, f'FROM "{bounce_sender}"')
                    if b_status == "OK" and b_nums and b_nums[0].split():
                        for uid in b_nums[0].split()[-25:]:
                            f_st, b_data = imap.fetch(uid, "(RFC822)")
                            if f_st == "OK" and b_data and isinstance(b_data[0], tuple):
                                raw_text = b_data[0][1].decode("utf-8", errors="ignore").lower()
                                is_bounce = any(
                                    marker in raw_text
                                    for marker in (
                                        "address not found",
                                        "wasn't delivered",
                                        "delivery status notification",
                                        "undelivered mail",
                                    )
                                )
                                if is_bounce:
                                    bounce_uids_to_trash.append(uid)
                                    for app in apps:
                                        c_email = app.get("contact_email", "").strip().lower()
                                        if c_email and app.get("status") == "applied" and c_email in raw_text:
                                            bounced_emails.add(c_email)

                # Move confirmed Delivery Status Notification / Address not found bounces out of INBOX to Trash
                if bounce_uids_to_trash:
                    for seq in set(bounce_uids_to_trash):
                        for trash_box in ('"[Gmail]/Trash"', '"[Gmail]/Bin"'):
                            try:
                                c_res, _ = imap.copy(seq, trash_box)
                                if c_res == "OK":
                                    break
                            except Exception:
                                continue
                        imap.store(seq, "+FLAGS", "\\Deleted")
                    imap.expunge()

                for app in apps:
                    c_email = app.get("contact_email", "").strip().lower()
                    if app.get("status") == "applied" and c_email in bounced_emails:
                        fallback_status = "web_todo" if app.get("apply_url") else "rejected"
                        update_application(
                            app["id"],
                            status=fallback_status,
                            reply_summary=f"Email bounced ({c_email} undeliverable); apply via website link."
                            if fallback_status == "web_todo"
                            else f"Email bounced ({c_email} undeliverable).",
                        )
                        app["status"] = fallback_status
                        replies += 1

                for app in apps:
                    if app.get("status") not in ("applied", "ignored"):
                        continue
                    c_email = app.get("contact_email", "").strip()
                    if not c_email or "@" not in c_email:
                        continue
                    domain = c_email.split("@", 1)[1].lower()
                    search_term = f'FROM "{c_email}"' if domain in ("gmail.com", "yahoo.com", "outlook.com") else f'FROM "{domain}"'
                    status, nums = imap.search(None, search_term)
                    if status != "OK" or not nums or not nums[0].split():
                        continue
                    latest_uid = nums[0].split()[-1]
                    f_status, msg_data = imap.fetch(latest_uid, "(RFC822)")
                    if f_status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                        continue
                    parsed = email.message_from_bytes(msg_data[0][1])
                    sender = parseaddr(parsed.get("From", ""))[1].lower()
                    if sender == user.lower():
                        continue
                    subject = _decode_str(parsed.get("Subject", ""))
                    snippet = _extract_body_snippet(parsed)
                    combined = f"{subject} {snippet}".lower()

                    if any(w in combined for w in INTERVIEW_WORDS):
                        new_status = "interview"
                    elif any(w in combined for w in REJECT_WORDS):
                        new_status = "rejected"
                    else:
                        new_status = "replied"

                    update_application(
                        app["id"],
                        status=new_status,
                        reply_summary=f"{subject}: {snippet}"[:240],
                    )
                    replies += 1
    except Exception as exc:
        logger.warning("IMAP sync error: %s", exc)

    return {"promoted": promoted, "replies": replies}


def send_daily_digest(summary: str, stats: dict[str, Any], apps: list[dict[str, Any]]) -> bool:
    """Send a concise daily analytics & web-queue digest email to the candidate's inbox."""
    user, app_password = get_smtp_config()
    if not user or not app_password:
        return False

    profile = load_profile()
    resume_email = profile.get("candidate", {}).get("resume_email", "").strip()
    recipients = [user]
    if resume_email and resume_email.lower() != user.lower():
        recipients.append(resume_email)

    by_status = stats.get("by_status", {})
    queued_drafts = by_status.get("drafted", 0)
    web_todos = [a for a in apps if a.get("status") == "web_todo"][-8:]
    recent_applied = [a for a in apps if a.get("status") in ("applied", "replied", "interview")][-10:]

    lines = [
        "Daily Internship Finder Report",
        "=" * 32,
        summary,
        "",
        f"Total Tracked: {stats.get('total', 0)}",
        f"Applied (Submitted): {stats.get('submitted', 0)}",
        f"Replied: {by_status.get('replied', 0)} | Interview: {by_status.get('interview', 0)} | Rejected: {by_status.get('rejected', 0)}",
        f"Queued Emails (1/day runway): {queued_drafts} days | Web Queue: {by_status.get('web_todo', 0)}",
        "",
    ]

    if queued_drafts < 5:
        lines.append(
            f"[ACTION NEEDED] Email queue is running low ({queued_drafts} remaining). Add more verified hiring emails to keep daily sending uninterrupted."
        )
        lines.append("")

    if recent_applied:
        lines.append("Recent Applied / Active:")
        for a in reversed(recent_applied):
            lines.append(f"- [{a['status'].upper()}] {a['company']} - {a['role']} ({a.get('contact_email') or a.get('apply_url')})")
        lines.append("")

    if web_todos:
        lines.append("Web Portals Waiting (No Email Contact):")
        for a in reversed(web_todos):
            lines.append(f"- {a['company']} ({a['role']}): {a.get('apply_url')}")

    msg = EmailMessage()
    msg["From"] = f"Internship Finder <{user}>"
    msg["To"] = ", ".join(recipients)
    low_flag = " [LOW QUEUE]" if queued_drafts < 5 else ""
    msg["Subject"] = (
        f"[Internship Report]{low_flag} Applied: {stats.get('submitted', 0)} | "
        f"Queue: {queued_drafts} | Replies: {stats.get('responded', 0)}"
    )
    msg.set_content("\n".join(lines))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
            smtp.login(user, app_password)
            smtp.send_message(msg)
        return True
    except Exception as exc:
        logger.warning("Daily digest email skipped: %s", type(exc).__name__)
        return False
