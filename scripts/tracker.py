#!/usr/bin/env python3
"""Internship Finder tracker CLI and offline-ready HTML analytics dashboard generator."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = BASE_DIR / "data" / "applications.json"
PROFILE_FILE = BASE_DIR / "profile.json"
DASHBOARD_FILE = BASE_DIR / "dashboard.html"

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


def now_iso() -> str:
    """Return current Addis Ababa ISO timestamp."""
    return datetime.now(ADD_TZ).isoformat(timespec="seconds")


def load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def normalize(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def refresh_statuses(data: dict) -> dict:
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


def compute_stats(data: dict) -> dict:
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


def render_dashboard(data: dict, profile: dict) -> None:
    """Write a self-contained HTML analytics panel with embedded JSON snapshot."""
    stats = compute_stats(data)
    payload = json.dumps({"data": data, "stats": stats, "profile": profile}, ensure_ascii=False)
    # Prevent closing script tag inside embedded JSON
    safe_payload = payload.replace("</", "<\\/")
    candidate_name = html.escape(profile.get("candidate", {}).get("name", "Candidate"))

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Internship Finder Analytics — {candidate_name}</title>
  <style>
    :root {{
      --bg: #0b1020;
      --surface: #131b31;
      --surface-2: #19233f;
      --border: #27345a;
      --text: #eef2ff;
      --muted: #9aa7c7;
      --accent: #6c8cff;
      --green: #22c55e;
      --amber: #f59e0b;
      --red: #ef4444;
      --purple: #a855f7;
      --cyan: #06b6d4;
      --slate: #64748b;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .container {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 28px 20px 60px;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-end;
      gap: 16px;
      margin-bottom: 24px;
      padding-bottom: 18px;
      border-bottom: 1px solid var(--border);
    }}
    h1 {{
      margin: 0 0 6px;
      font-size: 1.75rem;
      letter-spacing: -0.02em;
    }}
    .subtitle {{
      color: var(--muted);
      font-size: 0.92rem;
    }}
    .meta-pill {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 8px 14px;
      font-size: 0.85rem;
      color: var(--muted);
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 14px;
      margin-bottom: 24px;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px 18px;
    }}
    .kpi-label {{
      color: var(--muted);
      font-size: 0.8rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      margin-bottom: 6px;
    }}
    .kpi-value {{
      font-size: 1.9rem;
      font-weight: 700;
    }}
    .kpi-sub {{
      font-size: 0.8rem;
      color: var(--muted);
      margin-top: 4px;
    }}
    .charts-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }}
    .card h2 {{
      margin: 0 0 14px;
      font-size: 1.02rem;
      font-weight: 600;
    }}
    .bar-row {{
      margin-bottom: 12px;
    }}
    .bar-header {{
      display: flex;
      justify-content: space-between;
      font-size: 0.88rem;
      margin-bottom: 5px;
    }}
    .bar-track {{
      height: 10px;
      background: var(--surface-2);
      border-radius: 999px;
      overflow: hidden;
    }}
    .bar-fill {{
      height: 100%;
      border-radius: 999px;
      transition: width 0.3s ease;
    }}
    .controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 14px;
    }}
    input, select {{
      background: var(--surface-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 9px 12px;
      font-size: 0.9rem;
      outline: none;
    }}
    input {{ flex: 1; min-width: 220px; }}
    .table-wrap {{
      overflow-x: auto;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9rem;
    }}
    th, td {{
      text-align: left;
      padding: 11px 10px;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }}
    th {{
      color: var(--muted);
      font-weight: 600;
      font-size: 0.8rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}
    tr:hover td {{
      background: rgba(108, 140, 255, 0.05);
    }}
    .badge {{
      display: inline-block;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 0.76rem;
      font-weight: 600;
      text-transform: capitalize;
      white-space: nowrap;
    }}
    .st-applied {{ background: rgba(108,140,255,0.18); color: #9ab2ff; }}
    .st-drafted {{ background: rgba(6,182,212,0.18); color: #67e8f9; }}
    .st-web_todo {{ background: rgba(245,158,11,0.18); color: #fcd34d; }}
    .st-replied {{ background: rgba(34,197,94,0.18); color: #86efac; }}
    .st-interview {{ background: rgba(168,85,247,0.2); color: #d8b4fe; }}
    .st-ignored {{ background: rgba(100,116,139,0.25); color: #cbd5e1; }}
    .st-rejected {{ background: rgba(239,68,68,0.18); color: #fca5a5; }}
    a {{ color: #9ab2ff; text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .empty {{
      text-align: center;
      color: var(--muted);
      padding: 32px 12px;
    }}
    .runs-list {{
      display: grid;
      gap: 10px;
    }}
    .run-item {{
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px 14px;
      font-size: 0.88rem;
    }}
    .run-top {{
      display: flex;
      justify-content: space-between;
      color: var(--muted);
      font-size: 0.8rem;
      margin-bottom: 4px;
    }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>Internship Finder Analytics</h1>
        <div class="subtitle" id="candidate-sub">Loading profile...</div>
      </div>
      <div class="meta-pill" id="last-updated">Last updated: —</div>
    </header>

    <section class="kpi-grid" id="kpi-grid"></section>

    <section class="charts-grid">
      <div class="card">
        <h2>Status Breakdown</h2>
        <div id="status-bars"></div>
      </div>
      <div class="card">
        <h2>Tier Priority Pipeline</h2>
        <div id="tier-bars"></div>
      </div>
      <div class="card">
        <h2>Outreach Channels</h2>
        <div id="channel-bars"></div>
      </div>
    </section>

    <section class="card" style="margin-bottom: 24px;">
      <h2>Applications & Leads</h2>
      <div class="controls">
        <input id="search-input" type="text" placeholder="Search company, role, recruiter, email, or notes..." />
        <select id="tier-filter">
          <option value="all">All Tiers</option>
          <option value="ethiopia">1. Ethiopia (Hybrid / Onsite / Remote)</option>
          <option value="africa_remote">2. Africa (Full Remote)</option>
          <option value="global_remote">3. Global (Full Remote)</option>
        </select>
        <select id="status-filter">
          <option value="all">All Statuses</option>
          <option value="drafted">Drafted (Gmail Review)</option>
          <option value="web_todo">Web To-Do</option>
          <option value="applied">Applied</option>
          <option value="replied">Replied</option>
          <option value="interview">Interview</option>
          <option value="ignored">Ignored (No Reply)</option>
          <option value="rejected">Rejected</option>
        </select>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Company & Role</th>
              <th>Tier / Mode</th>
              <th>Channel & Contact</th>
              <th>Status</th>
              <th>Applied / Age</th>
              <th>Notes</th>
            </tr>
          </thead>
          <tbody id="apps-tbody"></tbody>
        </table>
      </div>
    </section>

    <section class="card">
      <h2>Daily Automation Run History</h2>
      <div class="runs-list" id="runs-list"></div>
    </section>
  </div>

  <script id="tracker-data" type="application/json">{safe_payload}</script>
  <script>
    const embedded = JSON.parse(document.getElementById("tracker-data").textContent);

    function esc(str) {{
      return String(str ?? "").replace(/[&<>"']/g, c => ({{
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
      }}[c]));
    }}

    function daysSince(iso) {{
      if (!iso) return null;
      const d = new Date(iso);
      if (isNaN(d)) return null;
      return Math.max(0, Math.floor((Date.now() - d.getTime()) / 86400000));
    }}

    function renderBarList(containerId, items, total) {{
      const el = document.getElementById(containerId);
      const denom = Math.max(total, 1);
      el.innerHTML = items.map(item => `
        <div class="bar-row">
          <div class="bar-header">
            <span>${{esc(item.label)}}</span>
            <strong>${{item.value}}</strong>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${{Math.round((item.value / denom) * 100)}}%; background:${{item.color}};"></div>
          </div>
        </div>
      `).join("");
    }}

    function render(state) {{
      const {{ data, stats, profile }} = state;
      const c = profile.candidate || {{}};
      document.getElementById("candidate-sub").textContent =
        `${{c.name || ""}} • ${{c.university || ""}} • Gmail: ${{c.connected_gmail || ""}}`;
      document.getElementById("last-updated").textContent =
        `Last updated: ${{stats.updated_at ? new Date(stats.updated_at).toLocaleString() : "Never"}}`;

      const st = stats.by_status || {{}};
      const kpis = [
        {{ label: "Total Tracked", value: stats.total, sub: `${{stats.total_runs}} daily runs` }},
        {{ label: "Applied", value: stats.submitted, sub: "Emails sent & web submitted" }},
        {{ label: "Drafted", value: st.drafted || 0, sub: "Ready in Gmail Drafts" }},
        {{ label: "Web Queue", value: st.web_todo || 0, sub: "Direct links to submit" }},
        {{ label: "Replied / Interview", value: (st.replied || 0) + (st.interview || 0), sub: `${{stats.response_rate_pct}}% response rate` }},
        {{ label: "Ignored", value: st.ignored || 0, sub: `No reply ≥ ${{data.ignored_after_days || 10}}d` }},
        {{ label: "Rejected", value: st.rejected || 0, sub: "Closed outcomes" }}
      ];
      document.getElementById("kpi-grid").innerHTML = kpis.map(k => `
        <div class="card">
          <div class="kpi-label">${{esc(k.label)}}</div>
          <div class="kpi-value">${{k.value}}</div>
          <div class="kpi-sub">${{esc(k.sub)}}</div>
        </div>
      `).join("");

      renderBarList("status-bars", [
        {{ label: "Drafted (Ready in Gmail)", value: st.drafted || 0, color: "var(--cyan)" }},
        {{ label: "Web To-Do", value: st.web_todo || 0, color: "var(--amber)" }},
        {{ label: "Applied (Waiting)", value: st.applied || 0, color: "var(--accent)" }},
        {{ label: "Replied", value: st.replied || 0, color: "var(--green)" }},
        {{ label: "Interview", value: st.interview || 0, color: "var(--purple)" }},
        {{ label: "Ignored", value: st.ignored || 0, color: "var(--slate)" }},
        {{ label: "Rejected", value: st.rejected || 0, color: "var(--red)" }}
      ], stats.total);

      const tr = stats.by_tier || {{}};
      renderBarList("tier-bars", [
        {{ label: "1. Ethiopia (Hybrid / Onsite / Remote)", value: tr.ethiopia || 0, color: "var(--green)" }},
        {{ label: "2. Africa (Full Remote)", value: tr.africa_remote || 0, color: "var(--accent)" }},
        {{ label: "3. Global (Full Remote)", value: tr.global_remote || 0, color: "var(--purple)" }}
      ], stats.total);

      const ch = stats.by_channel || {{}};
      renderBarList("channel-bars", [
        {{ label: "Email Outreach", value: ch.email || 0, color: "var(--cyan)" }},
        {{ label: "Web Application", value: ch.web || 0, color: "var(--amber)" }},
        {{ label: "Email + Web", value: ch.both || 0, color: "var(--green)" }}
      ], stats.total);

      const searchInput = document.getElementById("search-input");
      const tierFilter = document.getElementById("tier-filter");
      const statusFilter = document.getElementById("status-filter");

      function drawTable() {{
        const q = searchInput.value.trim().toLowerCase();
        const tf = tierFilter.value;
        const sf = statusFilter.value;
        const apps = (data.applications || []).filter(a => {{
          if (tf !== "all" && a.tier !== tf) return false;
          if (sf !== "all" && a.status !== sf) return false;
          if (q) {{
            const hay = [a.company, a.role, a.recruiter, a.contact_email, a.notes, a.reply_summary].join(" ").toLowerCase();
            if (!hay.includes(q)) return false;
          }}
          return true;
        }});

        const tbody = document.getElementById("apps-tbody");
        if (!apps.length) {{
          tbody.innerHTML = `<tr><td colspan="6" class="empty">No applications logged yet matching these filters.</td></tr>`;
          return;
        }}

        const tierNames = {{
          ethiopia: "Ethiopia",
          africa_remote: "Africa Remote",
          global_remote: "Global Remote"
        }};

        tbody.innerHTML = apps.slice().reverse().map(a => {{
          const age = daysSince(a.applied_at || a.created_at);
          const contactParts = [];
          if (a.recruiter) contactParts.push(`<div><strong>${{esc(a.recruiter)}}</strong></div>`);
          if (a.contact_email) contactParts.push(`<div>${{esc(a.contact_email)}}</div>`);
          if (a.apply_url) contactParts.push(`<div><a href="${{esc(a.apply_url)}}" target="_blank" rel="noopener">Open Link</a></div>`);
          return `
            <tr>
              <td>
                <strong>${{esc(a.company)}}</strong><br />
                <span style="color:var(--muted)">${{esc(a.role)}}</span>
              </td>
              <td>
                ${{esc(tierNames[a.tier] || a.tier)}}<br />
                <span style="color:var(--muted)">${{esc(a.work_mode || "")}}</span>
              </td>
              <td>
                <span style="color:var(--muted); text-transform:capitalize">${{esc(a.channel || "")}}</span>
                ${{contactParts.join("")}}
              </td>
              <td><span class="badge st-${{esc(a.status)}}">${{esc((a.status || "").replace("_", " "))}}</span></td>
              <td>
                ${{a.applied_at ? esc(a.applied_at.slice(0, 10)) : esc((a.created_at || "").slice(0, 10))}}<br />
                <span style="color:var(--muted)">${{age !== null ? age + "d ago" : ""}}</span>
              </td>
              <td>
                ${{esc(a.notes || "")}}
                ${{a.reply_summary ? `<div style="color:var(--green); margin-top:4px;">Reply: ${{esc(a.reply_summary)}}</div>` : ""}}
              </td>
            </tr>
          `;
        }}).join("");
      }}

      searchInput.oninput = drawTable;
      tierFilter.onchange = drawTable;
      statusFilter.onchange = drawTable;
      drawTable();

      const runs = (data.run_logs || []).slice().reverse();
      const runsEl = document.getElementById("runs-list");
      if (!runs.length) {{
        runsEl.innerHTML = `<div class="empty">No automated runs recorded yet.</div>`;
      }} else {{
        runsEl.innerHTML = runs.map(r => `
          <div class="run-item">
            <div class="run-top">
              <span>${{esc(r.timestamp)}}</span>
              <span>ET: ${{r.ethiopia_found || 0}} • AF: ${{r.africa_found || 0}} • GL: ${{r.global_found || 0}} • Drafts: ${{r.drafts_created || 0}} • Replies: ${{r.replies_found || 0}}</span>
            </div>
            <div>${{esc(r.summary || "")}}</div>
          </div>
        `).join("");
      }}
    }}

    render(embedded);
  </script>
</body>
</html>
"""
    DASHBOARD_FILE.write_text(html_doc, encoding="utf-8")


def cmd_add(args: argparse.Namespace) -> int:
    data = load_json(DATA_FILE, {"updated_at": None, "ignored_after_days": 10, "applications": [], "run_logs": []})
    profile = load_json(PROFILE_FILE, {})
    apps = data.setdefault("applications", [])

    norm_co = normalize(args.company)
    norm_email = normalize(args.contact_email)
    norm_url = normalize(args.apply_url)

    for existing in apps:
        same_co = norm_co and normalize(existing.get("company")) == norm_co
        same_email = norm_email and normalize(existing.get("contact_email")) == norm_email
        same_url = norm_url and normalize(existing.get("apply_url")) == norm_url
        if (same_co and same_email) or same_url or (same_co and not norm_email and not norm_url):
            print(json.dumps({"duplicate": True, "existing": existing}, ensure_ascii=False))
            return 0

    next_id = f"APP-{len(apps) + 1:04d}"
    ts = now_iso()
    record = {
        "id": next_id,
        "company": args.company.strip(),
        "role": args.role.strip(),
        "tier": args.tier,
        "work_mode": args.work_mode,
        "channel": args.channel,
        "status": args.status,
        "contact_email": (args.contact_email or "").strip(),
        "recruiter": (args.recruiter or "").strip(),
        "apply_url": (args.apply_url or "").strip(),
        "gmail_thread_id": (args.gmail_thread_id or "").strip(),
        "gmail_draft_id": (args.gmail_draft_id or "").strip(),
        "notes": (args.notes or "").strip(),
        "reply_summary": "",
        "created_at": ts,
        "applied_at": ts if args.status == "applied" else "",
        "updated_at": ts,
    }
    apps.append(record)
    refresh_statuses(data)
    save_json(DATA_FILE, data)
    render_dashboard(data, profile)
    print(json.dumps({"duplicate": False, "created": record}, ensure_ascii=False))
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    data = load_json(DATA_FILE, {"updated_at": None, "ignored_after_days": 10, "applications": [], "run_logs": []})
    profile = load_json(PROFILE_FILE, {})
    apps = data.get("applications", [])

    target = None
    for app in apps:
        if args.id and app.get("id") == args.id:
            target = app
            break
        if args.contact_email and normalize(app.get("contact_email")) == normalize(args.contact_email):
            target = app
            break
        if args.company and normalize(app.get("company")) == normalize(args.company):
            target = app
            break

    if not target:
        print(json.dumps({"updated": False, "error": "Application not found"}))
        return 1

    if args.status:
        target["status"] = args.status
        if args.status == "applied" and not target.get("applied_at"):
            target["applied_at"] = now_iso()
    if args.gmail_thread_id:
        target["gmail_thread_id"] = args.gmail_thread_id
    if args.gmail_draft_id:
        target["gmail_draft_id"] = args.gmail_draft_id
    if args.reply_summary:
        target["reply_summary"] = args.reply_summary
    if args.notes:
        target["notes"] = args.notes
    target["updated_at"] = now_iso()

    refresh_statuses(data)
    save_json(DATA_FILE, data)
    render_dashboard(data, profile)
    print(json.dumps({"updated": True, "application": target}, ensure_ascii=False))
    return 0


def cmd_exists(args: argparse.Namespace) -> int:
    data = load_json(DATA_FILE, {"applications": []})
    norm_co = normalize(args.company)
    norm_email = normalize(args.contact_email)
    norm_url = normalize(args.apply_url)
    for app in data.get("applications", []):
        if (norm_co and normalize(app.get("company")) == norm_co) or (
            norm_email and normalize(app.get("contact_email")) == norm_email
        ) or (norm_url and normalize(app.get("apply_url")) == norm_url):
            print(json.dumps({"exists": True, "id": app.get("id"), "status": app.get("status")}))
            return 0
    print(json.dumps({"exists": False}))
    return 0


def cmd_log_run(args: argparse.Namespace) -> int:
    data = load_json(DATA_FILE, {"updated_at": None, "ignored_after_days": 10, "applications": [], "run_logs": []})
    profile = load_json(PROFILE_FILE, {})
    entry = {
        "timestamp": now_iso(),
        "ethiopia_found": args.ethiopia_found,
        "africa_found": args.africa_found,
        "global_found": args.global_found,
        "drafts_created": args.drafts_created,
        "web_logged": args.web_logged,
        "replies_found": args.replies_found,
        "summary": args.summary,
    }
    data.setdefault("run_logs", []).append(entry)
    refresh_statuses(data)
    save_json(DATA_FILE, data)
    render_dashboard(data, profile)
    print(json.dumps({"logged": True, "stats": compute_stats(data)}, ensure_ascii=False))
    return 0


def cmd_refresh(_args: argparse.Namespace) -> int:
    data = load_json(DATA_FILE, {"updated_at": None, "ignored_after_days": 10, "applications": [], "run_logs": []})
    profile = load_json(PROFILE_FILE, {})
    refresh_statuses(data)
    save_json(DATA_FILE, data)
    render_dashboard(data, profile)
    print(json.dumps(compute_stats(data), indent=2, ensure_ascii=False))
    return 0


def cmd_stats(_args: argparse.Namespace) -> int:
    data = load_json(DATA_FILE, {"updated_at": None, "ignored_after_days": 10, "applications": [], "run_logs": []})
    pending_check = [
        {
            "id": a["id"],
            "company": a["company"],
            "contact_email": a.get("contact_email", ""),
            "gmail_thread_id": a.get("gmail_thread_id", ""),
            "gmail_draft_id": a.get("gmail_draft_id", ""),
            "status": a["status"],
        }
        for a in data.get("applications", [])
        if a.get("status") in ("drafted", "applied", "ignored")
    ]
    print(json.dumps({"stats": compute_stats(data), "open_outreach": pending_check}, indent=2, ensure_ascii=False))
    return 0


def cmd_export_sheets_batch(_args: argparse.Namespace) -> int:
    """Generate data/sheets_batch.json for `gsheets mutate batch`."""
    data = load_json(DATA_FILE, {"updated_at": None, "ignored_after_days": 10, "applications": [], "run_logs": []})
    apps = data.get("applications", [])
    runs = data.get("run_logs", [])

    analytics_rows = [
        ["Naol Samuel - Internship Finder Analytics", "Value", "Notes"],
        ["Last Updated", data.get("updated_at") or now_iso(), "Africa/Addis_Ababa"],
        ["Total Tracked", "=COUNTA(Applications!A2:A)", "All discovered opportunities"],
        ["Gmail Drafts Ready", '=COUNTIF(Applications!F2:F,"drafted")', "Open Gmail Drafts to review & send"],
        ["Web Queue (To Apply)", '=COUNTIF(Applications!F2:F,"web_todo")', "Web forms waiting for submission"],
        [
            "Applied (Total Submitted)",
            '=COUNTIF(Applications!F2:F,"applied")+COUNTIF(Applications!F2:F,"replied")+COUNTIF(Applications!F2:F,"interview")+COUNTIF(Applications!F2:F,"ignored")+COUNTIF(Applications!F2:F,"rejected")',
            "Sent emails & submitted web apps",
        ],
        ["Replied", '=COUNTIF(Applications!F2:F,"replied")', "Received response"],
        ["Interview", '=COUNTIF(Applications!F2:F,"interview")', "Interview stage"],
        ["Ignored (No Reply)", '=COUNTIF(Applications!F2:F,"ignored")', f"No reply >= {data.get('ignored_after_days', 10)} days"],
        ["Rejected", '=COUNTIF(Applications!F2:F,"rejected")', "Closed outcome"],
        ["", "", ""],
        ["Tier Breakdown", "Count", "Priority"],
        ["1. Ethiopia (Hybrid / Onsite / Remote)", '=COUNTIF(Applications!D2:D,"ethiopia")', "Priority 1"],
        ["2. Africa (Full Remote)", '=COUNTIF(Applications!D2:D,"africa_remote")', "Priority 2"],
        ["3. Global (Full Remote)", '=COUNTIF(Applications!D2:D,"global_remote")', "Priority 3"],
    ]

    app_rows = [
        [
            "ID",
            "Company",
            "Role",
            "Tier",
            "Work Mode",
            "Status",
            "Channel",
            "Contact Email",
            "Apply URL",
            "Created Date",
            "Applied Date",
            "Notes / Reply Summary",
        ]
    ]
    for a in apps:
        note_parts = [p for p in (a.get("notes", ""), a.get("reply_summary", "")) if p]
        app_rows.append(
            [
                a.get("id", ""),
                a.get("company", ""),
                a.get("role", ""),
                a.get("tier", ""),
                a.get("work_mode", ""),
                a.get("status", ""),
                a.get("channel", ""),
                a.get("contact_email", ""),
                a.get("apply_url", ""),
                (a.get("created_at", "") or "")[:10],
                (a.get("applied_at", "") or "")[:10],
                " | ".join(note_parts),
            ]
        )

    run_rows = [
        [
            "Timestamp",
            "Ethiopia Found",
            "Africa Found",
            "Global Found",
            "Drafts Created",
            "Web Logged",
            "Replies Found",
            "Summary",
        ]
    ]
    for r in runs:
        run_rows.append(
            [
                r.get("timestamp", ""),
                r.get("ethiopia_found", 0),
                r.get("africa_found", 0),
                r.get("global_found", 0),
                r.get("drafts_created", 0),
                r.get("web_logged", 0),
                r.get("replies_found", 0),
                r.get("summary", ""),
            ]
        )

    batch = [
        {"op": "write", "range": f"Analytics!A1:C{len(analytics_rows)}", "data": analytics_rows},
        {"op": "write", "range": f"Applications!A1:L{len(app_rows)}", "data": app_rows},
        {"op": "write", "range": f"Daily Runs!A1:H{len(run_rows)}", "data": run_rows},
    ]
    out_path = BASE_DIR / "data" / "sheets_batch.json"
    out_path.write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"batch_file": str(out_path), "applications": len(apps), "runs": len(runs)}))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Internship Finder Tracker & Analytics CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    add = sub.add_parser("add", help="Add a new opportunity/application")
    add.add_argument("--company", required=True)
    add.add_argument("--role", required=True)
    add.add_argument("--tier", choices=VALID_TIERS, required=True)
    add.add_argument("--work-mode", choices=VALID_MODES, required=True)
    add.add_argument("--channel", choices=VALID_CHANNELS, required=True)
    add.add_argument("--status", choices=VALID_STATUSES, default="drafted")
    add.add_argument("--contact-email", default="")
    add.add_argument("--recruiter", default="")
    add.add_argument("--apply-url", default="")
    add.add_argument("--gmail-thread-id", default="")
    add.add_argument("--gmail-draft-id", default="")
    add.add_argument("--notes", default="")
    add.set_defaults(func=cmd_add)

    upd = sub.add_parser("update", help="Update an existing application")
    upd.add_argument("--id", default="")
    upd.add_argument("--company", default="")
    upd.add_argument("--contact-email", default="")
    upd.add_argument("--status", choices=VALID_STATUSES)
    upd.add_argument("--gmail-thread-id", default="")
    upd.add_argument("--gmail-draft-id", default="")
    upd.add_argument("--reply-summary", default="")
    upd.add_argument("--notes", default="")
    upd.set_defaults(func=cmd_update)

    ex = sub.add_parser("exists", help="Check if company, email, or URL already tracked")
    ex.add_argument("--company", default="")
    ex.add_argument("--contact-email", default="")
    ex.add_argument("--apply-url", default="")
    ex.set_defaults(func=cmd_exists)

    lr = sub.add_parser("log-run", help="Log a daily search/outreach run")
    lr.add_argument("--ethiopia-found", type=int, default=0)
    lr.add_argument("--africa-found", type=int, default=0)
    lr.add_argument("--global-found", type=int, default=0)
    upd_opts = (
        ("--drafts-created", int, 0),
        ("--web-logged", int, 0),
        ("--replies-found", int, 0),
    )
    for flag, typ, default in upd_opts:
        lr.add_argument(flag, type=typ, default=default)
    lr.add_argument("--summary", required=True)
    lr.set_defaults(func=cmd_log_run)

    rf = sub.add_parser("refresh", help="Refresh statuses and regenerate dashboard.html")
    rf.set_defaults(func=cmd_refresh)

    st = sub.add_parser("stats", help="Show current analytics and open outreach items")
    st.set_defaults(func=cmd_stats)

    esb = sub.add_parser("export-sheets-batch", help="Generate data/sheets_batch.json for Google Sheets")
    esb.set_defaults(func=cmd_export_sheets_batch)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
