"""Live Python-only internship & junior web developer discovery across 3 priority tiers."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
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

EARLY_LEVEL_KEYWORDS = (
    "intern",
    "internship",
    "trainee",
    "apprentice",
    "junior",
    "entry",
    "entry-level",
    "graduate",
    "new grad",
    "student",
    "fellow",
)
NON_DEV_BLOCKLIST = (
    "counsel",
    "legal",
    "attorney",
    "lawyer",
    "social media",
    "marketing",
    "sales",
    "accountant",
    "accounting",
    "finance",
    "recruiter",
    "recruiting",
    "human resources",
    "content writer",
    "copywriter",
    "customer support",
    "customer success",
    "operations",
    "product manager",
    "project manager",
    "business development",
)
SENIOR_BLOCKLIST = (
    "senior",
    "sr.",
    "sr ",
    "staff ",
    "principal",
    "lead ",
    "tech lead",
    "team lead",
    "manager",
    "director",
    "architect",
    "head of",
    "vp ",
    "chief ",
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
)
WORLDWIDE_KEYWORDS = (
    "worldwide",
    "anywhere",
    "global",
    "remote",
    "work from anywhere",
    "international",
)
RESTRICTED_GEO_KEYWORDS = (
    "us only",
    "us-only",
    "usa only",
    "united states only",
    "u.s. only",
    "remote (us)",
    "remote, us",
    "us work authorization",
    "uk only",
    "eu only",
    "canada only",
    "australia only",
    "germany",
    "india)",
    "remote (india",
)

ETHIOPIA_SEED_COMPANIES: list[dict[str, str]] = [
    {
        "company": "Kacha DFS",
        "role": "Web / Frontend Software Intern",
        "work_mode": "hybrid",
        "contact_email": "info@kachadfs.com",
        "apply_url": "https://kacha.et",
        "notes": "Ethiopian digital financial services & mobile money platform.",
    },
    {
        "company": "Etta Solutions",
        "role": "Web & Software Engineering Intern",
        "work_mode": "onsite",
        "contact_email": "info@ettasolutions.com",
        "apply_url": "https://ettasolutions.com",
        "notes": "Addis Ababa mobility & enterprise software company.",
    },
    {
        "company": "WebSprix",
        "role": "Web & IT Systems Intern",
        "work_mode": "onsite",
        "contact_email": "info@websprix.com",
        "apply_url": "https://websprix.com",
        "notes": "Addis Ababa ISP, cloud, and digital services company.",
    },
    {
        "company": "EagleLion System Technology",
        "role": "Frontend / Web Software Intern",
        "work_mode": "onsite",
        "contact_email": "",
        "apply_url": "https://eaglelionsystems.com",
        "notes": "Addis Ababa fintech & enterprise software engineering firm.",
    },
    {
        "company": "Perago Information Systems",
        "role": "Web & E-Government Software Intern",
        "work_mode": "onsite",
        "contact_email": "",
        "apply_url": "https://peragosystems.com",
        "notes": "Addis Ababa enterprise web systems & digital procurement developer.",
    },
    {
        "company": "ArifPay",
        "role": "Frontend / Payment Web Intern",
        "work_mode": "hybrid",
        "contact_email": "",
        "apply_url": "https://arifpay.net",
        "notes": "Ethiopian fintech payment processor in Addis Ababa.",
    },
    {
        "company": "Moti Engineering",
        "role": "Software & IT Support Intern",
        "work_mode": "onsite",
        "contact_email": "",
        "apply_url": "https://motiengineering.com",
        "notes": "Addis Ababa banking technology & software systems company.",
    },
    {
        "company": "Yegara Host",
        "role": "Web Developer & Hosting Support Intern",
        "work_mode": "hybrid",
        "contact_email": "",
        "apply_url": "https://yegara.com",
        "notes": "Ethiopian web hosting & cloud infrastructure provider.",
    },
    {
        "company": "Excellerent Technology Solutions",
        "role": "Junior Software / Web Engineering Intern",
        "work_mode": "hybrid",
        "contact_email": "",
        "apply_url": "https://excellerent.com",
        "notes": "Software engineering consultancy with Addis Ababa delivery center.",
    },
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
        "notes": "Addis Ababa software engineering firm.",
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
    {
        "company": "Nexyovi Technologies",
        "role": "Software Engineering Intern",
        "work_mode": "hybrid",
        "contact_email": "contact@nexyovi.com",
        "apply_url": "https://www.nexyovi.com",
        "notes": "Bole Road, Addis Ababa; structured software engineering internships (React, Next.js, Node, Cloud).",
    },
    {
        "company": "Vintage Technologies PLC",
        "role": "Dashboard / Frontend Developer Intern",
        "work_mode": "onsite",
        "contact_email": "marketing@vintechplc.com",
        "apply_url": "https://vintechplc.com",
        "notes": "Meskel Flower, Addis Ababa; products include Emebet Jobs & Maraki.",
    },
    {
        "company": "Epion Computer Solutions",
        "role": "Website & Software Development Intern",
        "work_mode": "onsite",
        "contact_email": "info@epioncss.com",
        "apply_url": "https://epioncss.com",
        "notes": "Gollagul Tower, 22 Mazoria, Addis Ababa; ongoing web & custom software internships.",
    },
    {
        "company": "Blue Ocean Creatives",
        "role": "Software & Web Development Intern",
        "work_mode": "onsite",
        "contact_email": "contact@blueoceancreatives.com",
        "apply_url": "https://blueoceancreatives.com/",
        "notes": "Haya Hulet, Addis Ababa; custom digital solutions, ERP & web platforms.",
    },
    {
        "company": "Orbit Health",
        "role": "Web & Software Development Intern",
        "work_mode": "hybrid",
        "contact_email": "career@orbithealth.co",
        "apply_url": "https://orbithealth.co",
        "notes": "Addis Ababa; digital health & EMR software pioneer.",
    },
    {
        "company": "Birrama Digital Commerce PLC",
        "role": "Software Engineering Intern",
        "work_mode": "hybrid",
        "contact_email": "tamsul@birrama.com",
        "apply_url": "https://www.birrama.et",
        "notes": "Addis Ababa (Hayahulet); digital commerce, dashboards & APIs (actively welcomes 2nd/3rd-year CS students).",
    },
    {
        "company": "Shega Media and Technology PLC",
        "role": "Full-Stack Web Developer Intern",
        "work_mode": "hybrid",
        "contact_email": "commercial@shega.org",
        "apply_url": "https://shega.co",
        "notes": "Addis Ababa media, data & innovation tech company.",
    },
    {
        "company": "ELCOTECH",
        "role": "Web & Software Development Intern",
        "work_mode": "onsite",
        "contact_email": "ethiomk@elcotech.org",
        "apply_url": "https://elcotech.org",
        "notes": "Mexico, Addis Ababa; custom enterprise applications, web/mobile apps & cloud.",
    },
    {
        "company": "Anbessa IT Solutions",
        "role": "Web & Software Developer Intern",
        "work_mode": "onsite",
        "contact_email": "contact@anbessait.com",
        "apply_url": "https://anbessait.com",
        "notes": "Addis Ababa website design, software development & ERP agency.",
    },
    {
        "company": "Simbo Software PLC",
        "role": "Software & Web Development Intern",
        "work_mode": "onsite",
        "contact_email": "simbosoftware@gmail.com",
        "apply_url": "https://simbotechnology.com",
        "notes": "CMC, Bole, Addis Ababa; software engineering & web design enterprise.",
    },
    {
        "company": "Walet Software",
        "role": "Web & Software Support Intern",
        "work_mode": "onsite",
        "contact_email": "waletsoftware@gmail.com",
        "apply_url": "https://waletsoftware.com",
        "notes": "Addis Ababa IT support, software solutions & web services.",
    },
    {
        "company": "ETM Software PLC",
        "role": "Web & Mobile Software Intern",
        "work_mode": "onsite",
        "contact_email": "info@etmsoftwareplc.com",
        "apply_url": "https://etmsoftwareplc.com",
        "notes": "Africa Avenue, Addis Ababa; enterprise software, web & mobile apps.",
    },
    {
        "company": "PitronTech",
        "role": "Web & ERP Developer Intern",
        "work_mode": "onsite",
        "contact_email": "info@pitrontech.et",
        "apply_url": "https://pitrontech.et",
        "notes": "22 Bata Complex, Addis Ababa; enterprise ERP, fintech & web development.",
    },
    {
        "company": "Ahadubit Technologies PLC",
        "role": "Web & Odoo Software Intern",
        "work_mode": "onsite",
        "contact_email": "info@ahadubit.com",
        "apply_url": "https://ahadubit.com",
        "notes": "Megenagna, Addis Ababa; custom web/mobile apps & ERP software.",
    },
    {
        "company": "HillMark Ethiopia PLC",
        "role": "Software & Web Development Intern",
        "work_mode": "onsite",
        "contact_email": "hailua@hillmarkethiopia.com",
        "apply_url": "https://hillmarkethiopia.com",
        "notes": "Bole, Addis Ababa; custom software & HillMaster ERP systems.",
    },
    {
        "company": "Abronal Technologies",
        "role": "Enterprise Web Developer Intern",
        "work_mode": "onsite",
        "contact_email": "info@abronal.com",
        "apply_url": "https://abronal.com",
        "notes": "Bole, Addis Ababa; hospital/college management systems, ERP & web software.",
    },
    {
        "company": "Jethi Software Development PLC",
        "role": "Software & Web Developer Intern",
        "work_mode": "onsite",
        "contact_email": "info@jethitechnology.com",
        "apply_url": "https://jethitechnology.com",
        "notes": "Bulgaria, Addis Ababa; enterprise systems & custom software development.",
    },
]

AFRICA_SEED_COMPANIES: list[dict[str, str]] = [
    {
        "company": "M-KOPA",
        "role": "Remote Software / Web Engineering Intern",
        "work_mode": "remote",
        "contact_email": "info@m-kopa.com",
        "apply_url": "https://m-kopa.com",
        "notes": "Pan-African connected fintech across East & West Africa.",
    },
    {
        "company": "SeamlessHR",
        "role": "Frontend / Web Software Intern",
        "work_mode": "remote",
        "contact_email": "hello@seamlesshr.com",
        "apply_url": "https://seamlesshr.com",
        "notes": "African enterprise HR SaaS platform.",
    },
    {
        "company": "Kuda",
        "role": "Junior Frontend / Web Engineer",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://kuda.com",
        "notes": "Pan-African digital banking platform.",
    },
    {
        "company": "Chipper Cash",
        "role": "Software / Frontend Engineering Intern",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://chippercash.com",
        "notes": "Cross-border African fintech.",
    },
    {
        "company": "Cowrywise",
        "role": "Frontend Developer Intern",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://cowrywise.com",
        "notes": "African wealth-tech engineering team.",
    },
    {
        "company": "Nala",
        "role": "Remote Software / Web Intern",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://nala.com",
        "notes": "East African payments & cross-border fintech.",
    },
    {
        "company": "LemFi",
        "role": "Frontend / Web Developer Intern",
        "work_mode": "remote",
        "contact_email": "",
        "apply_url": "https://lemfi.com",
        "notes": "International remittance & fintech serving Africa.",
    },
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
    {
        "company": "Tobams Group",
        "role": "Remote Frontend Developer Intern",
        "work_mode": "remote",
        "contact_email": "theteam@tobamsgroup.com",
        "apply_url": "https://www.tobamsgroup.com/",
        "notes": "3-month pan-African remote frontend internship program (React / UI engineering).",
    },
    {
        "company": "Workpay",
        "role": "Software / Frontend Engineering Intern",
        "work_mode": "remote",
        "contact_email": "hello@myworkpay.com",
        "apply_url": "https://myworkpay.com/company/careers",
        "notes": "East Africa remote-friendly HR & payroll fintech (UTC+3 aligned).",
    },
    {
        "company": "Grey",
        "role": "Frontend / Web Engineering Intern",
        "work_mode": "remote",
        "contact_email": "hello@grey.co",
        "apply_url": "https://grey.bamboohr.com/careers",
        "notes": "Fully remote distributed pan-African fintech for cross-border payments.",
    },
    {
        "company": "Tunga",
        "role": "Junior / Intern Remote Web Developer",
        "work_mode": "remote",
        "contact_email": "hello@tunga.io",
        "apply_url": "https://tunga.io/jobs",
        "notes": "Pan-African remote developer network connecting African devs with international tech projects.",
    },
]

GLOBAL_SEED_COMPANIES: list[dict[str, str]] = [
    {
        "company": "MailerMen",
        "role": "Global Remote React Frontend Intern",
        "work_mode": "remote",
        "contact_email": "support@mailermen.com",
        "apply_url": "https://mailermen.com",
        "notes": "3-month worldwide async-friendly remote frontend internship (4h overlap with IST, ideal for EAT UTC+3).",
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


def matches_role(title: str, description: str = "", allow_untagged_frontend: bool = False) -> bool:
    t_low = title.lower()
    if any(bad in t_low for bad in SENIOR_BLOCKLIST):
        return False
    if any(bad in t_low for bad in NON_DEV_BLOCKLIST):
        return False
    # Require a web/software keyword in the TITLE itself (avoids matching "web" inside marketing/legal descriptions)
    has_web_title = any(k in t_low for k in WEB_KEYWORDS)
    has_level = any(k in t_low for k in EARLY_LEVEL_KEYWORDS)
    if not has_web_title:
        return False
    if allow_untagged_frontend:
        is_frontend = any(k in t_low for k in ("frontend", "front-end", "front end", "web developer", "full stack", "full-stack"))
        return has_level or is_frontend
    return has_level


def fetch_etcareers_it() -> list[dict[str, str]]:
    """Fetch live Ethiopian IT/Software postings from etcareers.com."""
    out: list[dict[str, str]] = []
    browser_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    try:
        r = requests.get("https://etcareers.com/s/it-jobs-in-ethiopia", headers=browser_headers, timeout=10)
        if r.status_code != 200:
            return out
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.select('a[href*="/jobs/"]'):
            href = str(a.get("href", "")).strip()
            if not href or href in ("/jobs", "/jobs/new"):
                continue
            title = " ".join(a.get_text(" ", strip=True).split())
            if len(title) < 6 or any(bad in title.lower() for bad in SENIOR_BLOCKLIST):
                continue
            if not any(k in title.lower() for k in ("intern", "software", "developer", "web", "frontend", "front-end", "engineer", "it ")):
                continue
            full_url = href if href.startswith("http") else f"https://etcareers.com{href}"
            out.append({"company": title[:65], "role": "IT / Software Role (Ethiopia)", "url": full_url})
            if len(out) >= 10:
                break
    except Exception as exc:
        logger.warning("ETCareers fetch failed: %s", exc)
    return out


def fetch_hn_whoishiring() -> list[dict[str, str]]:
    """Fetch latest 'Ask HN: Who is hiring?' remote early-career/frontend posts with direct emails."""
    out: list[dict[str, str]] = []
    try:
        search = requests.get(
            "https://hn.algolia.com/api/v1/search_by_date?query=Who+is+hiring&tags=story,author_whoishiring&hitsPerPage=10",
            headers=HEADERS,
            timeout=10,
        )
        if search.status_code != 200:
            return out
        hits = search.json().get("hits", [])
        if not hits:
            return out
        children: list[dict[str, Any]] = []
        for hit in hits:
            if "who is hiring" not in str(hit.get("title", "")).lower():
                continue
            story_id = hit.get("objectID")
            if not story_id:
                continue
            item = requests.get(f"https://hn.algolia.com/api/v1/items/{story_id}", headers=HEADERS, timeout=12)
            if item.status_code == 200:
                children.extend(item.json().get("children", []))

        for child in children:
            raw_html = child.get("text") or ""
            txt = BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True)
            low = txt.lower()
            if not txt or "remote" not in low:
                continue
            if any(skip in low for skip in ("seeking work", "willing to relocate", "closed", "no longer accepting")):
                continue
            if any(geo in low for geo in RESTRICTED_GEO_KEYWORDS):
                continue

            email = extract_email_from_text(txt)
            if not email:
                continue

            parts = [p.strip() for p in txt.split("|") if p.strip()]
            company = re.sub(r"\s*\(https?://[^)]+\)\s*", "", parts[0]).strip(" *:-")[:65] if parts else "HN Startup"
            if not company or company.lower().startswith("location:"):
                continue
            header_low = " | ".join(parts[:4]).lower()
            if any(onsite in header_low for onsite in ("onsite", "on-site", "in person", "in-person")):
                continue
            role_line = parts[1][:85] if len(parts) > 1 else "Remote Web / Software Engineer"
            first_chunk = f"{company} {role_line} {txt[:260]}".lower()
            if any(bad in role_line.lower() for bad in SENIOR_BLOCKLIST):
                continue
            if not any(k in first_chunk for k in ("intern", "student", "junior", "new grad", "frontend", "front-end", "web", "react", "javascript", "full stack", "full-stack")):
                continue

            url_match = re.search(r"https?://[^\s)>\"']+", txt)
            apply_url = url_match.group(0) if url_match else f"https://news.ycombinator.com/item?id={child.get('id')}"
            is_africa = any(re.search(rf"\b{re.escape(k)}\b", low) for k in AFRICA_KEYWORDS)
            out.append(
                {
                    "company": company,
                    "role": role_line,
                    "geo": "Africa / Remote" if is_africa else "Worldwide Remote",
                    "url": apply_url,
                    "email": email,
                    "source": "HN Who is Hiring",
                }
            )
    except Exception as exc:
        logger.warning("HN Who is Hiring fetch failed: %s", exc)
    return out


def fetch_weworkremotely() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    try:
        r = requests.get(
            "https://weworkremotely.com/categories/remote-front-end-programming-jobs.rss",
            headers=HEADERS,
            timeout=12,
        )
        if r.status_code != 200:
            return out
        root = ET.fromstring(r.text)
        for item in root.findall("./channel/item"):
            full_title = item.findtext("title", "").strip()
            link = item.findtext("link", "").strip()
            region = item.findtext("region", "Anywhere in the World").strip()
            desc = BeautifulSoup(item.findtext("description", ""), "html.parser").get_text(" ", strip=True)
            if ":" in full_title:
                company, role = [x.strip() for x in full_title.split(":", 1)]
            else:
                company, role = full_title, "Front-End Developer"
            if matches_role(role, desc, allow_untagged_frontend=True):
                out.append(
                    {
                        "company": company,
                        "role": role,
                        "geo": region or "Anywhere in the World",
                        "url": link,
                        "email": extract_email_from_text(desc),
                        "source": "WeWorkRemotely",
                    }
                )
    except Exception as exc:
        logger.warning("WeWorkRemotely fetch failed: %s", exc)
    return out


def fetch_himalayas() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    try:
        r = requests.get("https://himalayas.app/jobs/api?limit=50", headers=HEADERS, timeout=12)
        if r.status_code != 200:
            return out
        for j in r.json().get("jobs", []):
            title = str(j.get("title", ""))
            desc = BeautifulSoup(str(j.get("description", "")), "html.parser").get_text(" ", strip=True)
            seniority = " ".join(j.get("seniority") or []).lower()
            locs = [str(x) for x in (j.get("locationRestrictions") or [])]
            geo = ", ".join(locs) if locs else "Worldwide"
            if matches_role(f"{title} {seniority}", desc, allow_untagged_frontend=True):
                out.append(
                    {
                        "company": str(j.get("companyName", "")).strip(),
                        "role": title.strip(),
                        "geo": geo,
                        "url": str(j.get("applicationLink") or j.get("guid") or "").strip(),
                        "email": extract_email_from_text(desc),
                        "source": "Himalayas",
                    }
                )
    except Exception as exc:
        logger.warning("Himalayas fetch failed: %s", exc)
    return out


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

    # 1. Tier 1: Ethiopia (collect email-bearing leads first so web_todo doesn't starve emails)
    eth_candidates: list[DiscoveredLead] = []
    for item in ETHIOPIA_SEED_COMPANIES:
        if record_exists(data, company=item["company"], contact_email=item["contact_email"], apply_url=item["apply_url"]):
            continue
        email = item["contact_email"]
        if not email and enrich_emails:
            email = scrape_contact_email(item["apply_url"])
        eth_candidates.append(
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
        if sum(1 for x in eth_candidates if x.contact_email) >= target_ethiopia:
            break

    if len(eth_candidates) < target_ethiopia:
        for item in fetch_etcareers_it():
            if record_exists(data, company=item["company"], apply_url=item["url"]):
                continue
            email = scrape_contact_email(item["url"]) if enrich_emails else ""
            eth_candidates.append(
                DiscoveredLead(
                    company=item["company"],
                    role=item["role"],
                    tier="ethiopia",
                    work_mode="onsite",
                    contact_email=email,
                    apply_url=item["url"],
                    notes="Discovered live via ETCareers Ethiopia IT board.",
                )
            )

    eth_candidates.sort(key=lambda x: 0 if x.contact_email else 1)
    for cand in eth_candidates:
        if sum(1 for x in leads if x.tier == "ethiopia") >= target_ethiopia:
            break
        if can_take(cand.company, cand.contact_email, cand.apply_url):
            leads.append(cand)

    # 2. Live API pool for Africa Remote & Global Remote (HN direct emails first)
    api_pool: list[dict[str, str]] = []
    api_pool.extend(fetch_hn_whoishiring())
    api_pool.extend(fetch_weworkremotely())
    api_pool.extend(fetch_himalayas())

    for j in fetch_remotive():
        title = str(j.get("title", ""))
        desc = str(j.get("description", ""))
        if matches_role(title, desc, allow_untagged_frontend=True):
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
        if matches_role(title, desc, allow_untagged_frontend=True):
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
        if matches_role(title, desc, allow_untagged_frontend=True):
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
        if matches_role(title, desc, allow_untagged_frontend=True):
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

    # Prioritize email-bearing API leads before portal-only leads
    api_pool.sort(key=lambda x: 0 if x.get("email") else 1)

    af_count = 0
    gl_count = 0

    for item in api_pool:
        geo_low = item["geo"].lower()
        if any(bad in geo_low for bad in RESTRICTED_GEO_KEYWORDS):
            continue
        is_africa = any(re.search(rf"\b{re.escape(k)}\b", geo_low) for k in AFRICA_KEYWORDS)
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
                        apply_url=item["url"],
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

    # Top up Tier 2 (Africa Remote) from verified seed list, prioritizing email-verified companies
    af_seed_candidates: list[DiscoveredLead] = []
    if af_count < target_africa:
        for item in AFRICA_SEED_COMPANIES:
            if record_exists(data, company=item["company"], contact_email=item["contact_email"], apply_url=item["apply_url"]):
                continue
            email = item["contact_email"]
            if not email and enrich_emails:
                email = scrape_contact_email(item["apply_url"])
            af_seed_candidates.append(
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
            if sum(1 for x in af_seed_candidates if x.contact_email) >= (target_africa - af_count):
                break

        af_seed_candidates.sort(key=lambda x: 0 if x.contact_email else 1)
        for cand in af_seed_candidates:
            if af_count >= target_africa:
                break
            if can_take(cand.company, cand.contact_email, cand.apply_url):
                leads.append(cand)
                af_count += 1

    # Top up Tier 3 (Global Remote) from verified seed list
    if gl_count < target_global:
        for item in GLOBAL_SEED_COMPANIES:
            if gl_count >= target_global:
                break
            if can_take(item["company"], item["contact_email"], item["apply_url"]):
                leads.append(
                    DiscoveredLead(
                        company=item["company"],
                        role=item["role"],
                        tier="global_remote",
                        work_mode=item["work_mode"],
                        contact_email=item["contact_email"],
                        apply_url=item["apply_url"],
                        notes=item["notes"],
                    )
                )
                gl_count += 1

    return leads
