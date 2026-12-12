"""One-shot CLI runner for GitHub Actions / Cron: sync replies, discover leads, auto-send via Gmail SMTP, and refresh dashboard.html."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from cloud_discovery import discover_leads
from cloud_mailer import (
    compose_cover_letter,
    is_email_domain_valid,
    is_mailer_configured,
    save_local_draft,
    send_application_email,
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


def main() -> int:
    ensure_seeded()
    profile = load_profile()
    settings = profile.get("settings", {})
    t_eth = int(settings.get("daily_target_ethiopia", 5))
    t_af = int(settings.get("daily_target_africa_remote", 4))
    t_gl = int(settings.get("daily_target_global_remote", 3))

    data = load_data()
    refresh_statuses(data)
    save_data(data)

    sync_res = sync_inbox_replies()

    flushed = {"sent": 0, "failed": 0}
    if is_mailer_configured():
        flushed = send_pending_drafts(max_per_batch=15, delay_seconds=3.0)

    leads = discover_leads(
        target_ethiopia=t_eth,
        target_africa=t_af,
        target_global=t_gl,
        enrich_emails=True,
    )

    eth_found = sum(1 for x in leads if x.tier == "ethiopia")
    af_found = sum(1 for x in leads if x.tier == "africa_remote")
    gl_found = sum(1 for x in leads if x.tier == "global_remote")

    emails_sent = flushed.get("sent", 0)
    drafts_created = 0
    web_logged = 0

    for lead in leads:
        if lead.contact_email and is_email_domain_valid(lead.contact_email):
            subject, body = compose_cover_letter(
                lead.company, lead.role, lead.tier, lead.work_mode, profile
            )
            save_local_draft(lead.company, body)
            if is_mailer_configured():
                try:
                    msg_id = send_application_email(lead.contact_email, subject, body)
                    created, _ = add_application(
                        company=lead.company,
                        role=lead.role,
                        tier=lead.tier,
                        work_mode=lead.work_mode,
                        channel="both" if lead.apply_url else "email",
                        status="applied",
                        contact_email=lead.contact_email,
                        apply_url=lead.apply_url,
                        notes=f"{lead.notes} [Auto-sent via SMTP]".strip(),
                        message_id=msg_id,
                    )
                    if created:
                        emails_sent += 1
                        time.sleep(3.0)
                except Exception as exc:
                    logger.error("SMTP send failed for %s: %s", lead.company, exc)
                    created, _ = add_application(
                        company=lead.company,
                        role=lead.role,
                        tier=lead.tier,
                        work_mode=lead.work_mode,
                        channel="both" if lead.apply_url else "email",
                        status="drafted",
                        contact_email=lead.contact_email,
                        apply_url=lead.apply_url,
                        notes=f"{lead.notes} [Draft saved; SMTP retry pending]".strip(),
                    )
                    if created:
                        drafts_created += 1
            else:
                created, _ = add_application(
                    company=lead.company,
                    role=lead.role,
                    tier=lead.tier,
                    work_mode=lead.work_mode,
                    channel="both" if lead.apply_url else "email",
                    status="drafted",
                    contact_email=lead.contact_email,
                    apply_url=lead.apply_url,
                    notes=f"{lead.notes} [Draft ready; configure GMAIL_APP_PASSWORD to auto-send]".strip(),
                )
                if created:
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

    summary = (
        f"Automated cloud run: found {len(leads)} new leads "
        f"(ET {eth_found}, AF {af_found}, GL {gl_found}); "
        f"auto-sent {emails_sent} emails, saved {drafts_created} drafts, "
        f"queued {web_logged} web portals, synced {sync_res['replies']} replies."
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
            "| Total Tracked | Applied | Drafted | Web Queue | Replied | Interview | Ignored | Rejected |",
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
