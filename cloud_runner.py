"""One-shot CLI runner for GitHub Actions / Cron: sync replies, discover leads, queue email leads, send strictly 1 email/day via Gmail SMTP, and refresh dashboard.html."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from cloud_discovery import discover_leads
from cloud_mailer import (
    compose_cover_letter,
    count_sent_today,
    is_email_domain_valid,
    is_mailer_configured,
    save_local_draft,
    send_daily_digest,
    send_pending_drafts,
    sync_inbox_replies,
)
from cloud_storage import (
    BASE_DIR,
    add_application,
    append_run_log,
    compute_stats,
    ensure_seeded,
    load_data,
    load_profile,
    refresh_statuses,
    save_data,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("internship.runner")


def _queue_email_lead(lead, profile: dict, tag: str) -> bool:
    """Compose cover letter, save local draft, and add a queued email lead to the tracker."""
    _subject, body = compose_cover_letter(
        lead.company, lead.role, lead.tier, lead.work_mode, profile
    )
    save_local_draft(lead.company, body)
    created, _ = add_application(
        company=lead.company,
        role=lead.role,
        tier=lead.tier,
        work_mode=lead.work_mode,
        channel="both" if lead.apply_url else "email",
        status="drafted",
        contact_email=lead.contact_email,
        apply_url=lead.apply_url,
        notes=f"{lead.notes} {tag}".strip(),
    )
    return created


def main() -> int:
    ensure_seeded()
    profile = load_profile()
    settings = profile.get("settings", {})
    daily_email_limit = max(1, int(settings.get("daily_email_limit", 1)))
    t_eth = int(settings.get("daily_target_ethiopia", 5))
    t_af = int(settings.get("daily_target_africa_remote", 4))
    t_gl = int(settings.get("daily_target_global_remote", 3))

    data = load_data()
    refresh_statuses(data)
    save_data(data)

    # 1. Sync Gmail Sent/Inbox replies & bounces first
    sync_res = sync_inbox_replies()

    # 2. Discover new leads and QUEUE email-bearing ones as `drafted` (paced 1/day instead of bursting)
    leads = discover_leads(
        target_ethiopia=t_eth,
        target_africa=t_af,
        target_global=t_gl,
        enrich_emails=True,
    )

    eth_found = sum(1 for x in leads if x.tier == "ethiopia")
    af_found = sum(1 for x in leads if x.tier == "africa_remote")
    gl_found = sum(1 for x in leads if x.tier == "global_remote")

    drafts_created = 0
    web_logged = 0

    for lead in leads:
        if lead.contact_email and is_email_domain_valid(lead.contact_email):
            if _queue_email_lead(lead, profile, "[Queued for 1/day SMTP send]"):
                drafts_created += 1
        else:
            created, _ = add_application(
                company=lead.company,
                role=lead.role,
                tier=lead.tier,
                work_mode=lead.work_mode,
                channel="web",
                status="web_todo",
                apply_url=lead.apply_url,
                notes=lead.notes,
            )
            if created:
                web_logged += 1

    # 3. Auto-refill buffer if fewer than 5 email-bearing drafts remain in queue
    pre_stats = compute_stats(load_data())
    if pre_stats.get("by_status", {}).get("drafted", 0) < 5:
        extra_leads = discover_leads(
            target_ethiopia=10,
            target_africa=8,
            target_global=10,
            enrich_emails=True,
        )
        for lead in extra_leads:
            if lead.contact_email and is_email_domain_valid(lead.contact_email):
                if _queue_email_lead(lead, profile, "[Auto-refill for 1/day SMTP send]"):
                    drafts_created += 1

    # 4. Enforce strict daily pacing (default: 1 email per day in Africa/Addis_Ababa time)
    already_sent_today = count_sent_today(load_data())
    remaining_today = max(0, daily_email_limit - already_sent_today)
    flushed: dict = {"sent": 0, "failed": 0, "sent_companies": []}
    if is_mailer_configured() and remaining_today > 0:
        flushed = send_pending_drafts(max_per_batch=remaining_today, delay_seconds=3.0)

    emails_sent = int(flushed.get("sent", 0))
    sent_companies = flushed.get("sent_companies", [])
    sent_note = f" ({', '.join(sent_companies)})" if sent_companies else ""
    if already_sent_today >= daily_email_limit and emails_sent == 0:
        sent_note = f" (daily limit {daily_email_limit}/day already met)"

    mid_stats = compute_stats(load_data())
    queue_remaining = mid_stats.get("by_status", {}).get("drafted", 0)

    summary = (
        f"Automated cloud run: found {len(leads)} new leads "
        f"(ET {eth_found}, AF {af_found}, GL {gl_found}); "
        f"sent {emails_sent}/{daily_email_limit} email today{sent_note}, "
        f"queued {drafts_created} new drafts ({queue_remaining} days in queue), "
        f"logged {web_logged} web portals, synced {sync_res['replies']} replies."
    )
    append_run_log(
        ethiopia_found=eth_found,
        africa_found=af_found,
        global_found=gl_found,
        emails_sent=emails_sent,
        drafts_created=drafts_created,
        web_logged=web_logged,
        replies_found=sync_res["replies"],
        summary=summary,
    )

    tracker_py = BASE_DIR / "scripts" / "tracker.py"
    if tracker_py.exists():
        subprocess.run([sys.executable, str(tracker_py), "refresh"], check=False)

    final_data = load_data()
    final_stats = compute_stats(final_data)
    apps = final_data.get("applications", [])

    if is_mailer_configured():
        send_daily_digest(summary, final_stats, apps)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_file:
        st = final_stats.get("by_status", {})
        md_lines = [
            "## Internship Finder Analytics",
            f"**{summary}**",
            "",
            "| Total Tracked | Applied | Queued (1/day) | Web Queue | Replied | Interview | Ignored | Rejected |",
            "| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
            f"| {final_stats['total']} | {final_stats['submitted']} | {st.get('drafted', 0)} | {st.get('web_todo', 0)} | {st.get('replied', 0)} | {st.get('interview', 0)} | {st.get('ignored', 0)} | {st.get('rejected', 0)} |",
            "",
            "### Recent Applications",
            "| ID | Company | Tier | Status | Contact / Link |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for a in reversed(apps[-15:]):
            contact = a.get("contact_email") or a.get("apply_url") or ""
            md_lines.append(f"| `{a['id']}` | {a['company']} | `{a['tier']}` | `{a['status']}` | {contact} |")
        Path(summary_file).write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(json.dumps({"summary": summary, "stats": final_stats}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
