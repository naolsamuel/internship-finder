"""Live Python-only internship & junior web developer discovery across 3 priority tiers."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

import requests
from bs4 import BeautifulSoup

from cloud_storage import load_data, record_exists

logger = logging.getLogger("internship.discovery")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; InternshipFinderBot/1.0; +https://github.com)",
    "Accept": "application/json, text/html;q=0.9",
}

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
IGNORED_EMAIL_PARTS = (
    "noreply",
    "no-reply",
    "example",
    "sentry.io",
    "wixpress",
    "cloudflare",
    "schema.org",
    "w3.org",
    "abebe",
    "bikila",
    "john.doe",
    "janedoe",
    "placeholder",
    "yourname",
    "sample",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".webp",
)
HIRING_PREFIXES = (
    "hr",
    "jobs",
    "job",
    "career",
    "careers",
    "recruit",
    "recruitment",
    "recruiting",
    "talent",
    "intern",
    "internships",
    "hiring",
    "apply",
)
GENERAL_PREFIXES = ("hello", "info", "contact", "team", "office")

TECH_KEYWORDS = (
    "intern",
    "internship",
    "trainee",
    "apprentice",
    "junior",
    "entry",
    "graduate",
    "fellow",
)
WEB_KEYWORDS = (
    "web",
    "frontend",
    "front-end",
    "front end",
    "javascript",
    "typescript",
    "html",
    "css",
    "react",
    "vue",
    "next.js",
    "ui/ux",
    "ui developer",
    "software",
    "developer",
    "engineer",
    "full stack",
    "full-stack",
)
AFRICA_KEYWORDS = (
    "africa",
    "ethiopia",
    "kenya",
    "nigeria",
    "ghana",
    "rwanda",
    "uganda",
    "south africa",
    "egypt",
    "emea",
    "utc+3",
    "eat",
)
WORLDWIDE_KEYWORDS = (
    "worldwide",
    "anywhere",
    "global",
    "remote",
    "work from anywhere",
    "international",
)

# Verified Ethiopian & Pan-African software/tech companies checked live when job boards yield fewer email leads.
ETHIOPIA_SEED_COMPANIES: list[dict[str, str]] = [
    {
        "company": "Hamat Technology Solutions PLC",
        "role": "Software & Web Support Intern",
        "work_mode": "onsite",
        "contact_email": "hamattechnologysolutions@gmail.com",
        "apply_url": "https://hahu.jobs",
        "notes": "Bole Medhanialem, Addis Ababa; IT & software internship.",
    },
    {
        "company": "Abyssinia Software",
        "role": "Web & Software Developer Intern",
        "work_mode": "onsite",
        "contact_email": "",
        "apply_url": "https://abyssiniasoftware.com",
        "notes": "Addis Ababa software engineering firm; check contact/careers page.",
    },
    {
        "company": "Apposit LLC",
        "role": "Junior Web / Software Engineering Intern",
        "work_mode": "hybrid",
        "contact_email": "",
        "apply_url": "https://www.apposit.com",
        "notes": "Addis Ababa engineering consultancy building scalable web/mobile platforms.",
    },
    {
        "company": "Kifiya Financial Technology",
        "role": "Software / Frontend Engineering Intern",
        "work_mode": "hybrid",
        "contact_email": "",
        "apply_url": "https://kifiya.com",
        "notes": "Addis Ababa fintech & digital payment infrastructure leader.",
    },
    {
        "company": "Chapa Financial Technologies",
        "role": "Web / Frontend Developer Intern",
        "work_mode": "hybrid",
        "contact_email": "",
        "apply_url": "https://chapa.co",
        "notes": "Ethiopian payment gateway & developer-first fintech.",
    },
    {
        "company": "Gebeya Inc.",
        "role": "Frontend / Web Software Trainee",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://www.gebeya.com",
        "notes": "Pan-African & Ethiopian tech talent marketplace and engineering hub.",
    },
    {
        "company": "Qene Technologies",
        "role": "Frontend / Interactive Web Intern",
        "work_mode": "hybrid",
        "contact_email": "",
        "apply_url": "https://qenetech.com",
        "notes": "Addis Ababa tech & game/software studio.",
    },
    {
        "company": "IE Network Solutions",
        "role": "IT & Web Systems Intern",
        "work_mode": "onsite",
        "contact_email": "",
        "apply_url": "https://ienetworksolutions.com",
        "notes": "Addis Ababa enterprise IT, cloud, and digital solutions provider.",
    },
    {
        "company": "2F Capital",
        "role": "Software / Web Developer Intern",
        "work_mode": "onsite",
        "contact_email": "",
        "apply_url": "https://2fcapital.com",
        "notes": "Addis Ababa fintech and enterprise software house.",
    },
    {
        "company": "Cnet Software Technologies",
        "role": "Web & ERP Developer Intern",
        "work_mode": "onsite",
        "contact_email": "",
        "apply_url": "https://cnet.et",
        "notes": "Addis Ababa ERP and enterprise software company.",
    },
    {
        "company": "Kudu Technologies",
        "role": "Web Developer Intern",
        "work_mode": "hybrid",
        "contact_email": "",
        "apply_url": "https://kudutech.com",
        "notes": "Ethiopian web & software development agency.",
    },
]

AFRICA_SEED_COMPANIES: list[dict[str, str]] = [
    {
        "company": "Andela",
        "role": "Early-Career / Junior Web Developer Network",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://www.andela.com/talent",
        "notes": "Global/Pan-African remote engineering network.",
    },
    {
        "company": "ALX / The Room",
        "role": "Software Engineering Fellowship & Placement",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://www.alxafrica.com",
        "notes": "Pan-African software engineering career pathway.",
    },
    {
        "company": "Turing",
        "role": "Remote Junior Frontend Developer",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://www.turing.com/jobs",
        "notes": "Remote global engineering platform open across Africa.",
    },
    {
        "company": "Turaco",
        "role": "Remote Tech / Software Intern",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://turaco.insure/careers",
        "notes": "Pan-African insurtech operating across East & West Africa.",
    },
    {
        "company": "Wave Mobile Money",
        "role": "Software Engineering Intern",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://www.wave.com/en/careers/",
        "notes": "African mobile money platform with remote-friendly engineering.",
    },
]


@dataclass
class DiscoveredLead:
    company: str
    role: str
    tier: str
    work_mode: str
    contact_email: str
    apply_url: str
    notes: str


def _classify_email(addr: str) -> int:
    """Return 2 for hiring-specific inbox, 1 for general contact inbox, 0 to reject."""
    if not addr or "@" not in addr:
        return 0
    low = addr.strip().lower()
    if any(bad in low for bad in IGNORED_EMAIL_PARTS):
        return 0
    local = low.split("@", 1)[0]
    for p in HIRING_PREFIXES:
        if local == p or local.startswith((f"{p}.", f"{p}-", f"{p}_")):
            return 2
    for p in GENERAL_PREFIXES:
        if local == p or local.startswith((f"{p}.", f"{p}-", f"{p}_")):
            return 1
    return 0


def extract_email_from_text(text: str) -> str:
    """Return only plausible hiring or general company contact emails, never demo/personal addresses."""
    if not text:
        return ""
    candidates = EMAIL_RE.findall(text)
    hiring: list[str] = []
    general: list[str] = []
    for raw in candidates:
        score = _classify_email(raw)
        if score == 2:
            hiring.append(raw)
        elif score == 1:
            general.append(raw)
    return (hiring or general or [""])[0]


def scrape_contact_email(url: str) -> str:
    """Best-effort fetch of a company URL (and /careers or /contact) to find a hiring/contact email."""
    if not url or not url.startswith("http"):
        return ""
    base = url.rstrip("/")
    found: list[str] = []
    for target in (f"{base}/careers", f"{base}/contact", base):
        try:
            resp = requests.get(target, headers=HEADERS, timeout=5)
            if resp.status_code >= 400:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.select("a[href^='mailto:']"):
                href = str(a.get("href", ""))
                mail = href.replace("mailto:", "").split("?")[0].strip()
                if _classify_email(mail) > 0:
                    found.append(mail)
            text_email = extract_email_from_text(soup.get_text(" ", strip=True))
            if text_email:
                found.append(text_email)
        except requests.exceptions.Timeout:
            if target == base:
                break
            continue
        except Exception:
            continue
    return extract_email_from_text(" ".join(found))


def matches_role(title: str, description: str = "") -> bool:
    hay = f"{title} {description}".lower()
    has_web = any(k in hay for k in WEB_KEYWORDS)
    has_level = any(k in title.lower() for k in TECH_KEYWORDS)
    return has_web and has_level


def fetch_remotive() -> list[dict[str, Any]]:
    try:
        r = requests.get("https://remotive.com/api/remote-jobs?category=software-dev&limit=60", headers=HEADERS, timeout=12)
        if r.status_code == 200:
            return r.json().get("jobs", [])
    except Exception as exc:
        logger.warning("Remotive fetch failed: %s", exc)
    return []


def fetch_remoteok() -> list[dict[str, Any]]:
    try:
        r = requests.get("https://remoteok.com/api", headers=HEADERS, timeout=12)
        if r.status_code == 200:
            rows = r.json()
            return [x for x in rows if isinstance(x, dict) and x.get("company")]
    except Exception as exc:
        logger.warning("RemoteOK fetch failed: %s", exc)
    return []


def fetch_arbeitnow() -> list[dict[str, Any]]:
    try:
        r = requests.get("https://www.arbeitnow.com/api/job-board-api", headers=HEADERS, timeout=12)
        if r.status_code == 200:
            return r.json().get("data", [])
    except Exception as exc:
        logger.warning("Arbeitnow fetch failed: %s", exc)
    return []


def fetch_jobicy() -> list[dict[str, Any]]:
    try:
        r = requests.get("https://jobicy.com/api/v2/remote-jobs?count=50&industry=dev", headers=HEADERS, timeout=12)
        if r.status_code == 200:
            return r.json().get("jobs", [])
    except Exception as exc:
        logger.warning("Jobicy fetch failed: %s", exc)
    return []


def discover_leads(
    target_ethiopia: int = 5,
    target_africa: int = 4,
    target_global: int = 3,
    enrich_emails: bool = True,
) -> list[DiscoveredLead]:
    """Discover fresh deduplicated leads across Ethiopia, Africa remote, and Global remote."""
    data = load_data()
    leads: list[DiscoveredLead] = []
    seen_companies: set[str] = set()

    def can_take(company: str, email: str, url: str) -> bool:
        key = company.strip().lower()
        if not key or key in seen_companies:
            return False
        if record_exists(data, company=company, contact_email=email, apply_url=url):
            return False
        seen_companies.add(key)
        return True

    # 1. Tier 1: Ethiopia (verified seed + live contact email discovery)
    eth_count = 0
    for item in ETHIOPIA_SEED_COMPANIES:
        if eth_count >= target_ethiopia:
            break
        email = item["contact_email"]
        if not email and enrich_emails:
            email = scrape_contact_email(item["apply_url"])
        if can_take(item["company"], email, item["apply_url"]):
            leads.append(
                DiscoveredLead(
                    company=item["company"],
                    role=item["role"],
                    tier="ethiopia",
                    work_mode=item["work_mode"],
                    contact_email=email,
                    apply_url=item["apply_url"],
                    notes=item["notes"],
                )
            )
            eth_count += 1

    # 2. Live API pool for Africa Remote & Global Remote
    api_pool: list[dict[str, str]] = []

    for j in fetch_remotive():
        title = str(j.get("title", ""))
        desc = str(j.get("description", ""))
        if matches_role(title, desc):
            api_pool.append(
                {
                    "company": str(j.get("company_name", "")).strip(),
                    "role": title.strip(),
                    "geo": str(j.get("candidate_required_location", "")).strip(),
                    "url": str(j.get("url", "")).strip(),
                    "email": extract_email_from_text(desc),
                    "source": "Remotive",
                }
            )

    for j in fetch_remoteok():
        title = str(j.get("position", ""))
        desc = str(j.get("description", ""))
        if matches_role(title, desc):
            api_pool.append(
                {
                    "company": str(j.get("company", "")).strip(),
                    "role": title.strip(),
                    "geo": str(j.get("location", "Worldwide")).strip(),
                    "url": str(j.get("url", "")).strip(),
                    "email": extract_email_from_text(desc),
                    "source": "RemoteOK",
                }
            )

    for j in fetch_jobicy():
        title = str(j.get("jobTitle", ""))
        desc = str(j.get("jobDescription", ""))
        if matches_role(title, desc):
            api_pool.append(
                {
                    "company": str(j.get("companyName", "")).strip(),
                    "role": title.strip(),
                    "geo": str(j.get("jobGeo", "Anywhere")).strip(),
                    "url": str(j.get("url", "")).strip(),
                    "email": extract_email_from_text(desc),
                    "source": "Jobicy",
                }
            )

    for j in fetch_arbeitnow():
        if not j.get("remote"):
            continue
        title = str(j.get("title", ""))
        desc = str(j.get("description", ""))
        if matches_role(title, desc):
            api_pool.append(
                {
                    "company": str(j.get("company_name", "")).strip(),
                    "role": title.strip(),
                    "geo": str(j.get("location", "Remote")).strip(),
                    "url": str(j.get("url", "")).strip(),
                    "email": extract_email_from_text(desc),
                    "source": "Arbeitnow",
                }
            )

    # Split API pool into Africa Remote vs Global Remote
    af_count = 0
    gl_count = 0

    for item in api_pool:
        geo_low = item["geo"].lower()
        is_africa = any(k in geo_low for k in AFRICA_KEYWORDS)
        is_global = not geo_low or any(k in geo_low for k in WORLDWIDE_KEYWORDS)

        if is_africa and af_count < target_africa:
            if can_take(item["company"], item["email"], item["url"]):
                leads.append(
                    DiscoveredLead(
                        company=item["company"],
                        role=item["role"],
                        tier="africa_remote",
                        work_mode="remote",
                        contact_email=item["email"],
                        apply_url=item["apply_url"] if "apply_url" in item else item["url"],
                        notes=f"Discovered live via {item['source']} ({item['geo']}).",
                    )
                )
                af_count += 1
        elif is_global and gl_count < target_global:
            if can_take(item["company"], item["email"], item["url"]):
                leads.append(
                    DiscoveredLead(
                        company=item["company"],
                        role=item["role"],
                        tier="global_remote",
                        work_mode="remote",
                        contact_email=item["email"],
                        apply_url=item["url"],
                        notes=f"Discovered live via {item['source']} ({item['geo'] or 'Worldwide'}).",
                    )
                )
                gl_count += 1

    # Top up Tier 2 (Africa Remote) from verified seed list if live APIs had fewer Africa-specific intern posts
    for item in AFRICA_SEED_COMPANIES:
        if af_count >= target_africa:
            break
        email = item["contact_email"]
        if not email and enrich_emails:
            email = scrape_contact_email(item["apply_url"])
        if can_take(item["company"], email, item["apply_url"]):
            leads.append(
                DiscoveredLead(
                    company=item["company"],
                    role=item["role"],
                    tier="africa_remote",
                    work_mode=item["work_mode"],
                    contact_email=email,
                    apply_url=item["apply_url"],
                    notes=item["notes"],
                )
            )
            af_count += 1

    return leads
