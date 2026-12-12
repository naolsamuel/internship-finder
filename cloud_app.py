"""24/7 Cloud Internship Finder & Auto-Applier (FastAPI + APScheduler + Live Analytics)."""

from __future__ import annotations

import hmac
import html
import json
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from cloud_discovery import discover_leads
from cloud_mailer import (
    compose_cover_letter,
    get_smtp_config,
    is_mailer_configured,
    save_local_draft,
    send_application_email,
    send_pending_drafts,
    sync_inbox_replies,
)
from cloud_storage import (
    VALID_STATUSES,
    add_application,
    append_run_log,
    compute_stats,
    ensure_seeded,
    load_data,
    load_profile,
    refresh_statuses,
    save_data,
    update_application,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("internship.app")

_RUN_LOCK = threading.Lock()
_SCHEDULER: BackgroundScheduler | None = None


class StatusPatch(BaseModel):
    status: str
    notes: str | None = None


def _require_admin(
    x_admin_token: str | None = None,
    token: str | None = None,
) -> None:
    expected = os.environ.get("ADMIN_TOKEN", "").strip()
    if not expected:
        return
    provided = (x_admin_token or token or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing admin token")


def run_daily_cycle(send_emails: bool = True, enrich_emails: bool = True) -> dict[str, Any]:
    """Execute one full sync -> discover -> auto-send -> log cycle."""
    if not _RUN_LOCK.acquire(blocking=False):
        return {"skipped": True, "reason": "A run is already in progress"}

    try:
        profile = load_profile()
        settings = profile.get("settings", {})
        t_eth = int(settings.get("daily_target_ethiopia", 5))
        t_af = int(settings.get("daily_target_africa_remote", 4))
        t_gl = int(settings.get("daily_target_global_remote", 3))

        # 1. Refresh age-based statuses & check Gmail Sent/Inbox via IMAP
        data = load_data()
        refresh_statuses(data)
        save_data(data)
        sync_res = sync_inbox_replies()

        # 2. If SMTP is configured, first flush any existing drafted items
        flushed = {"sent": 0, "failed": 0}
        if send_emails and is_mailer_configured():
            flushed = send_pending_drafts(max_per_batch=15, delay_seconds=3.0)

        # 3. Discover fresh leads across the 3 priority tiers
        leads = discover_leads(
            target_ethiopia=t_eth,
            target_africa=t_af,
            target_global=t_gl,
            enrich_emails=enrich_emails,
        )

        eth_found = sum(1 for x in leads if x.tier == "ethiopia")
        af_found = sum(1 for x in leads if x.tier == "africa_remote")
        gl_found = sum(1 for x in leads if x.tier == "global_remote")

        emails_sent = flushed.get("sent", 0)
        drafts_created = 0
        web_logged = 0

        for lead in leads:
            if lead.contact_email:
                subject, body = compose_cover_letter(
                    lead.company, lead.role, lead.tier, lead.work_mode, profile
                )
                save_local_draft(lead.company, body)
                if send_emails and is_mailer_configured():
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
                            notes=f"{lead.notes} [Auto-sent via Railway SMTP]".strip(),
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
            f"Cloud auto-run: found {len(leads)} new leads "
            f"(ET {eth_found}, AF {af_found}, GL {gl_found}); "
            f"auto-sent {emails_sent} emails, saved {drafts_created} drafts, "
            f"queued {web_logged} web portals, synced {sync_res['replies']} replies."
        )
        run_entry = append_run_log(
            ethiopia_found=eth_found,
            africa_found=af_found,
            global_found=gl_found,
            emails_sent=emails_sent,
            drafts_created=drafts_created,
            web_logged=web_logged,
            replies_found=sync_res["replies"],
            summary=summary,
        )
        logger.info(summary)
        return {"ok": True, "run": run_entry, "stats": compute_stats(load_data())}
    finally:
        _RUN_LOCK.release()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _SCHEDULER
    ensure_seeded()
    cron_hour = int(os.environ.get("CRON_HOUR_EAT", "9"))
    cron_minute = int(os.environ.get("CRON_MINUTE_EAT", "0"))
    _SCHEDULER = BackgroundScheduler(timezone="Africa/Addis_Ababa")
    _SCHEDULER.add_job(
        run_daily_cycle,
        "cron",
        hour=cron_hour,
        minute=cron_minute,
        id="daily_internship_finder",
        replace_existing=True,
        misfire_grace_time=3600,
    )
    _SCHEDULER.start()
    logger.info("Scheduler started: daily at %02d:%02d Africa/Addis_Ababa", cron_hour, cron_minute)
    try:
        yield
    finally:
        if _SCHEDULER:
            _SCHEDULER.shutdown(wait=False)


app = FastAPI(title="Internship Finder 24/7 Cloud Auto-Applier", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, Any]:
    gmail_user, _ = get_smtp_config()
    next_run = None
    if _SCHEDULER:
        job = _SCHEDULER.get_job("daily_internship_finder")
        if job and job.next_run_time:
            next_run = job.next_run_time.isoformat()
    return {
        "status": "ok",
        "smtp_configured": is_mailer_configured(),
        "gmail_user": gmail_user or None,
        "next_scheduled_run": next_run,
        "admin_protected": bool(os.environ.get("ADMIN_TOKEN", "").strip()),
    }


@app.get("/api/state")
def get_state() -> dict[str, Any]:
    data = load_data()
    profile = load_profile()
    stats = compute_stats(data)
    gmail_user, _ = get_smtp_config()
    next_run = None
    if _SCHEDULER:
        job = _SCHEDULER.get_job("daily_internship_finder")
        if job and job.next_run_time:
            next_run = job.next_run_time.isoformat()
    return {
        "data": data,
        "stats": stats,
        "profile": profile,
        "cloud": {
            "smtp_configured": is_mailer_configured(),
            "gmail_user": gmail_user,
            "next_scheduled_run": next_run,
            "admin_protected": bool(os.environ.get("ADMIN_TOKEN", "").strip()),
        },
    }


@app.post("/api/run-now")
def api_run_now(
    x_admin_token: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> JSONResponse:
    _require_admin(x_admin_token, token)
    res = run_daily_cycle(send_emails=True, enrich_emails=True)
    return JSONResponse(res)


@app.post("/api/send-drafts")
def api_send_drafts(
    x_admin_token: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> JSONResponse:
    _require_admin(x_admin_token, token)
    if not is_mailer_configured():
        raise HTTPException(
            status_code=400,
            detail="GMAIL_USER and GMAIL_APP_PASSWORD are not configured yet on Railway.",
        )
    res = send_pending_drafts(max_per_batch=20, delay_seconds=3.0)
    return JSONResponse({"ok": True, **res, "stats": compute_stats(load_data())})


@app.post("/api/apps/{app_id}/status")
def api_update_status(
    app_id: str,
    patch: StatusPatch,
    x_admin_token: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> JSONResponse:
    _require_admin(x_admin_token, token)
    if patch.status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status: {patch.status}")
    updated = update_application(app_id, status=patch.status, notes=patch.notes)
    if not updated:
        raise HTTPException(status_code=404, detail="Application not found")
    return JSONResponse({"ok": True, "application": updated, "stats": compute_stats(load_data())})


@app.get("/", response_class=HTMLResponse)
def dashboard() -> str:
    state = get_state()
    payload = json.dumps(state, ensure_ascii=False).replace("</", "<\\/")
    candidate_name = html.escape(state.get("profile", {}).get("candidate", {}).get("name", "Naol Samuel"))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>24/7 Internship Auto-Applier — {candidate_name}</title>
  <style>
    :root {{
      --bg: #0b1020; --surface: #131b31; --surface-2: #19233f; --border: #27345a;
      --text: #eef2ff; --muted: #9aa7c7; --accent: #6c8cff; --green: #22c55e;
      --amber: #f59e0b; --red: #ef4444; --purple: #a855f7; --cyan: #06b6d4; --slate: #64748b;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
    .container {{ max-width: 1280px; margin: 0 auto; padding: 24px 18px 60px; }}
    header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 14px; margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid var(--border); }}
    h1 {{ margin: 0 0 6px; font-size: 1.65rem; letter-spacing: -0.02em; }}
    .subtitle {{ color: var(--muted); font-size: 0.9rem; }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    button {{ cursor: pointer; background: var(--accent); color: #fff; border: 0; border-radius: 10px; padding: 9px 14px; font-weight: 600; font-size: 0.88rem; }}
    button.secondary {{ background: var(--surface-2); border: 1px solid var(--border); color: var(--text); }}
    button:disabled {{ opacity: 0.55; cursor: not-allowed; }}
    .banner {{ margin-bottom: 18px; padding: 12px 16px; border-radius: 12px; border: 1px solid var(--border); background: var(--surface); display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; align-items: center; font-size: 0.88rem; }}
    .banner.warn {{ border-color: rgba(245,158,11,0.5); background: rgba(245,158,11,0.08); }}
    .banner.ok {{ border-color: rgba(34,197,94,0.45); background: rgba(34,197,94,0.08); }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 16px; }}
    .kpi-label {{ color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 4px; }}
    .kpi-value {{ font-size: 1.8rem; font-weight: 700; }}
    .kpi-sub {{ font-size: 0.78rem; color: var(--muted); margin-top: 3px; }}
    .charts-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; margin-bottom: 20px; }}
    .card h2 {{ margin: 0 0 12px; font-size: 1rem; }}
    .bar-row {{ margin-bottom: 10px; }}
    .bar-header {{ display: flex; justify-content: space-between; font-size: 0.85rem; margin-bottom: 4px; }}
    .bar-track {{ height: 9px; background: var(--surface-2); border-radius: 999px; overflow: hidden; }}
    .bar-fill {{ height: 100%; border-radius: 999px; }}
    .controls {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }}
    input, select {{ background: var(--surface-2); color: var(--text); border: 1px solid var(--border); border-radius: 10px; padding: 8px 12px; font-size: 0.88rem; outline: none; }}
    input {{ flex: 1; min-width: 200px; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }}
    th {{ color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }}
    .badge {{ display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 0.75rem; font-weight: 600; text-transform: capitalize; }}
    .st-applied {{ background: rgba(108,140,255,0.18); color: #9ab2ff; }}
    .st-drafted {{ background: rgba(6,182,212,0.18); color: #67e8f9; }}
    .st-web_todo {{ background: rgba(245,158,11,0.18); color: #fcd34d; }}
    .st-replied {{ background: rgba(34,197,94,0.18); color: #86efac; }}
    .st-interview {{ background: rgba(168,85,247,0.2); color: #d8b4fe; }}
    .st-ignored {{ background: rgba(100,116,139,0.25); color: #cbd5e1; }}
    .st-rejected {{ background: rgba(239,68,68,0.18); color: #fca5a5; }}
    a {{ color: #9ab2ff; text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .runs-list {{ display: grid; gap: 10px; }}
    .run-item {{ background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px; padding: 12px; font-size: 0.86rem; }}
    .run-top {{ display: flex; justify-content: space-between; color: var(--muted); font-size: 0.78rem; margin-bottom: 4px; gap: 8px; flex-wrap: wrap; }}
    .mini-btn {{ padding: 4px 9px; font-size: 0.75rem; border-radius: 7px; margin-top: 5px; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>24/7 Cloud Internship Auto-Applier</h1>
        <div class="subtitle" id="candidate-sub">Loading...</div>
      </div>
      <div class="actions">
        <button id="run-btn" onclick="triggerRun()">Run Search &amp; Auto-Apply Now</button>
        <button id="send-btn" class="secondary" onclick="sendDrafts()">Send Pending Drafts</button>
        <button class="secondary" onclick="setAdminToken()">Admin Token</button>
      </div>
    </header>

    <div id="cloud-banner" class="banner"></div>
    <section class="kpi-grid" id="kpi-grid"></section>

    <section class="charts-grid">
      <div class="card"><h2>Status Breakdown</h2><div id="status-bars"></div></div>
      <div class="card"><h2>Tier Priority Pipeline</h2><div id="tier-bars"></div></div>
      <div class="card"><h2>Outreach Channels</h2><div id="channel-bars"></div></div>
    </section>

    <section class="card" style="margin-bottom: 20px;">
      <h2>Applications &amp; Leads</h2>
      <div class="controls">
        <input id="search-input" type="text" placeholder="Search company, role, email, or notes..." />
        <select id="tier-filter">
          <option value="all">All Tiers</option>
          <option value="ethiopia">1. Ethiopia</option>
          <option value="africa_remote">2. Africa Remote</option>
          <option value="global_remote">3. Global Remote</option>
        </select>
        <select id="status-filter">
          <option value="all">All Statuses</option>
          <option value="applied">Applied</option>
          <option value="drafted">Drafted</option>
          <option value="web_todo">Web To-Do</option>
          <option value="replied">Replied</option>
          <option value="interview">Interview</option>
          <option value="ignored">Ignored</option>
          <option value="rejected">Rejected</option>
        </select>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Company &amp; Role</th><th>Tier / Mode</th><th>Contact</th><th>Status</th><th>Date</th><th>Notes</th></tr></thead>
          <tbody id="apps-tbody"></tbody>
        </table>
      </div>
    </section>

    <section class="card">
      <h2>Automated Run History</h2>
      <div class="runs-list" id="runs-list"></div>
    </section>
  </div>

  <script id="initial-state" type="application/json">{payload}</script>
  <script>
    let STATE = JSON.parse(document.getElementById("initial-state").textContent);
    const urlToken = new URLSearchParams(location.search).get("token");
    if (urlToken) localStorage.setItem("internship_admin_token", urlToken);

    function esc(s) {{
      return String(s ?? "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));
    }}

    function getToken() {{ return localStorage.getItem("internship_admin_token") || ""; }}

    function setAdminToken() {{
      const t = prompt("Enter ADMIN_TOKEN:", getToken());
      if (t !== null) localStorage.setItem("internship_admin_token", t.trim());
    }}

    async function apiPost(path, body) {{
      const headers = {{"Content-Type": "application/json"}};
      if (getToken()) headers["X-Admin-Token"] = getToken();
      const res = await fetch(path, {{ method: "POST", headers, body: body ? JSON.stringify(body) : undefined }});
      const data = await res.json().catch(() => ({{}}));
      if (!res.ok) throw new Error(data.detail || "Request failed");
      return data;
    }}

    async function refreshState() {{
      const res = await fetch("/api/state");
      STATE = await res.json();
      render(STATE);
    }}

    async function triggerRun() {{
      const btn = document.getElementById("run-btn");
      btn.disabled = true; btn.textContent = "Running...";
      try {{
        await apiPost("/api/run-now");
        await refreshState();
      }} catch (e) {{ alert(e.message); }}
      finally {{ btn.disabled = false; btn.textContent = "Run Search & Auto-Apply Now"; }}
    }}

    async function sendDrafts() {{
      const btn = document.getElementById("send-btn");
      btn.disabled = true; btn.textContent = "Sending...";
      try {{
        const r = await apiPost("/api/send-drafts");
        alert(`Sent ${{r.sent}} email(s), failed ${{r.failed}}.`);
        await refreshState();
      }} catch (e) {{ alert(e.message); }}
      finally {{ btn.disabled = false; btn.textContent = "Send Pending Drafts"; }}
    }}

    async function markApplied(id) {{
      try {{
        await apiPost(`/api/apps/${{id}}/status`, {{ status: "applied" }});
        await refreshState();
      }} catch (e) {{ alert(e.message); }}
    }}

    function renderBarList(id, items, total) {{
      const denom = Math.max(total, 1);
      document.getElementById(id).innerHTML = items.map(i => `
        <div class="bar-row">
          <div class="bar-header"><span>${{esc(i.label)}}</span><strong>${{i.value}}</strong></div>
          <div class="bar-track"><div class="bar-fill" style="width:${{Math.round((i.value/denom)*100)}}%;background:${{i.color}};"></div></div>
        </div>`).join("");
    }}

    function render(state) {{
      const {{ data, stats, profile, cloud }} = state;
      const c = profile.candidate || {{}};
      document.getElementById("candidate-sub").textContent =
        `${{c.name || ""}} • ${{c.university || ""}} • Next daily cloud run: ${{cloud.next_scheduled_run ? new Date(cloud.next_scheduled_run).toLocaleString() : "09:00 EAT"}}`;

      const banner = document.getElementById("cloud-banner");
      if (cloud.smtp_configured) {{
        banner.className = "banner ok";
        banner.innerHTML = `<div><strong>24/7 Cloud Auto-Send ACTIVE</strong> — Sending from <code>${{esc(cloud.gmail_user)}}</code> every day at 09:00 EAT (even if your PC &amp; power are off).</div>`;
      }} else {{
        banner.className = "banner warn";
        banner.innerHTML = `<div><strong>Gmail SMTP not configured yet</strong> — Cloud discovery &amp; dashboard are live 24/7, but emails stay in <code>drafted</code> until <code>GMAIL_USER</code> &amp; <code>GMAIL_APP_PASSWORD</code> are added in Railway Variables.</div>`;
      }}

      const st = stats.by_status || {{}};
      const kpis = [
        {{ label: "Total Tracked", value: stats.total, sub: `${{stats.total_runs}} total runs` }},
        {{ label: "Applied", value: stats.submitted, sub: "Sent emails & web submitted" }},
        {{ label: "Drafted", value: st.drafted || 0, sub: "Waiting to send" }},
        {{ label: "Web Queue", value: st.web_todo || 0, sub: "Open link & click Mark Applied" }},
        {{ label: "Replied / Interview", value: (st.replied||0)+(st.interview||0), sub: `${{stats.response_rate_pct}}% response rate` }},
        {{ label: "Ignored", value: st.ignored || 0, sub: "No reply >= 10d" }},
        {{ label: "Rejected", value: st.rejected || 0, sub: "Closed" }}
      ];
      document.getElementById("kpi-grid").innerHTML = kpis.map(k => `
        <div class="card"><div class="kpi-label">${{esc(k.label)}}</div><div class="kpi-value">${{k.value}}</div><div class="kpi-sub">${{esc(k.sub)}}</div></div>`).join("");

      renderBarList("status-bars", [
        {{ label: "Applied (Waiting)", value: st.applied||0, color: "var(--accent)" }},
        {{ label: "Drafted", value: st.drafted||0, color: "var(--cyan)" }},
        {{ label: "Web To-Do", value: st.web_todo||0, color: "var(--amber)" }},
        {{ label: "Replied", value: st.replied||0, color: "var(--green)" }},
        {{ label: "Interview", value: st.interview||0, color: "var(--purple)" }},
        {{ label: "Ignored", value: st.ignored||0, color: "var(--slate)" }},
        {{ label: "Rejected", value: st.rejected||0, color: "var(--red)" }}
      ], stats.total);

      const tr = stats.by_tier || {{}};
      renderBarList("tier-bars", [
        {{ label: "1. Ethiopia", value: tr.ethiopia||0, color: "var(--green)" }},
        {{ label: "2. Africa Remote", value: tr.africa_remote||0, color: "var(--accent)" }},
        {{ label: "3. Global Remote", value: tr.global_remote||0, color: "var(--purple)" }}
      ], stats.total);

      const ch = stats.by_channel || {{}};
      renderBarList("channel-bars", [
        {{ label: "Email", value: ch.email||0, color: "var(--cyan)" }},
        {{ label: "Web", value: ch.web||0, color: "var(--amber)" }},
        {{ label: "Both", value: ch.both||0, color: "var(--green)" }}
      ], stats.total);

      function drawTable() {{
        const q = document.getElementById("search-input").value.trim().toLowerCase();
        const tf = document.getElementById("tier-filter").value;
        const sf = document.getElementById("status-filter").value;
        const apps = (data.applications || []).filter(a => {{
          if (tf !== "all" && a.tier !== tf) return false;
          if (sf !== "all" && a.status !== sf) return false;
          if (q && ![a.company,a.role,a.contact_email,a.notes,a.reply_summary].join(" ").toLowerCase().includes(q)) return false;
          return true;
        }});
        document.getElementById("apps-tbody").innerHTML = apps.slice().reverse().map(a => `
          <tr>
            <td><strong>${{esc(a.company)}}</strong><br><span style="color:var(--muted)">${{esc(a.role)}}</span></td>
            <td>${{esc(a.tier)}}<br><span style="color:var(--muted)">${{esc(a.work_mode)}}</span></td>
            <td>
              ${{a.contact_email ? `<div>${{esc(a.contact_email)}}</div>` : ""}}
              ${{a.apply_url ? `<div><a href="${{esc(a.apply_url)}}" target="_blank" rel="noopener">Open Link</a></div>` : ""}}
            </td>
            <td>
              <span class="badge st-${{esc(a.status)}}">${{esc((a.status||"").replace("_"," "))}}</span>
              ${{a.status === "web_todo" ? `<div><button class="secondary mini-btn" onclick="markApplied('${{esc(a.id)}}')">Mark Applied</button></div>` : ""}}
            </td>
            <td>${{esc((a.applied_at || a.created_at || "").slice(0,10))}}</td>
            <td>${{esc(a.notes || "")}}${{a.reply_summary ? `<div style="color:var(--green);margin-top:4px;">Reply: ${{esc(a.reply_summary)}}</div>` : ""}}</td>
          </tr>`).join("") || `<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:24px;">No matches.</td></tr>`;
      }}

      document.getElementById("search-input").oninput = drawTable;
      document.getElementById("tier-filter").onchange = drawTable;
      document.getElementById("status-filter").onchange = drawTable;
      drawTable();

      const runs = (data.run_logs || []).slice().reverse();
      document.getElementById("runs-list").innerHTML = runs.map(r => `
        <div class="run-item">
          <div class="run-top">
            <span>${{esc(r.timestamp)}}</span>
            <span>ET: ${{r.ethiopia_found||0}} • AF: ${{r.africa_found||0}} • GL: ${{r.global_found||0}} • Sent: ${{r.emails_sent||0}} • Drafts: ${{r.drafts_created||0}} • Replies: ${{r.replies_found||0}}</span>
          </div>
          <div>${{esc(r.summary || "")}}</div>
        </div>`).join("") || `<div style="color:var(--muted)">No runs yet.</div>`;
    }}

    render(STATE);
  </script>
</body>
</html>"""
