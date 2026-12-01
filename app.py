import csv
import os
import re
import time
import random
from datetime import datetime
from pathlib import Path
from typing import List

from ddgs import DDGS
from fastapi import BackgroundTasks, FastAPI, File, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright
from pydantic import BaseModel
from pypdf import PdfReader

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)
LOG_CSV = Path("applied_jobs.csv")

state = {
    "running": False,
    "applied_count": 0,
    "logs": [],
    "jobs": [],
    "profile": {
        "first_name": "K.",
        "last_name": "Saravanakumar",
        "email": "",
        "phone": "",
        "linkedin": "",
        "github": "",
        "location": "Chennai, India",
        "role": "Angular Developer",
        "experience": "2",
        "skills": ["Angular", "TypeScript", "JavaScript", "RxJS", "Angular Material", "REST API"],
        "resume_path": "",
        "auto_submit": True,
    },
}


def add_log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    state["logs"].append(f"[{ts}] {msg}")
    state["logs"] = state["logs"][-80:]


def load_applied_urls() -> set:
    if not LOG_CSV.exists():
        return set()
    with open(LOG_CSV, "r", encoding="utf-8") as f:
        return {row["url"] for row in csv.DictReader(f) if "url" in row}


def save_job_record(title: str, portal: str, url: str, status: str):
    record = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "title": title,
        "portal": portal,
        "url": url,
        "status": status,
    }
    state["jobs"].insert(0, record)
    state["jobs"] = state["jobs"][:50]

    exists = LOG_CSV.exists()
    with open(LOG_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(record.keys()))
        if not exists:
            writer.writeheader()
        writer.writerow(record)


@app.get("/")
def serve_home():
    return FileResponse("static/index.html")


@app.post("/api/upload-resume")
async def upload_resume(file: UploadFile = File(...)):
    save_path = UPLOAD_DIR / "resume.pdf"
    save_path.write_bytes(await file.read())

    reader = PdfReader(str(save_path))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)

    email = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", text)
    phone = re.search(r"(?:\+91[\-\s]?)?[6-9]\d{9}", text)
    linkedin = re.search(r"https?://(?:www\.)?linkedin\.com/in/[\w\-/%]+", text, re.I)
    github = re.search(r"https?://(?:www\.)?github\.com/[\w\-]+", text, re.I)

    known_skills = [
        "Angular", "TypeScript", "JavaScript", "RxJS", "Angular Material",
        "HTML", "CSS", "REST API", "Python", "Django", "MongoDB", "Git"
    ]
    found_skills = [s for s in known_skills if re.search(rf"\b{re.escape(s)}\b", text, re.I)]

    p = state["profile"]
    p["resume_path"] = str(save_path.resolve())
    if email:
        p["email"] = email.group(0)
    if phone:
        p["phone"] = phone.group(0)
    if linkedin:
        p["linkedin"] = linkedin.group(0)
    if github:
        p["github"] = github.group(0)
    if found_skills:
        p["skills"] = found_skills

    add_log(f"Parsed resume '{file.filename}' | Email: {p['email'] or 'Not found'} | Skills: {', '.join(p['skills'])}")
    return {"status": "ok", "profile": p}


class ProfileUpdate(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone: str
    linkedin: str = ""
    github: str = ""
    location: str = "Chennai, India"
    role: str = "Angular Developer"
    auto_submit: bool = True


@app.post("/api/profile")
def update_profile(data: ProfileUpdate):
    state["profile"].update(data.model_dump())
    add_log(f"Profile updated: {data.first_name} {data.last_name} | Role: {data.role} | Auto-Submit: {data.auto_submit}")
    return {"status": "ok", "profile": state["profile"]}


def search_no_login_jobs(role: str, location: str, max_results: int = 12) -> List[dict]:
    """Searches Greenhouse and Lever public boards for direct no-login job forms."""
    queries = [
        f'site:boards.greenhouse.io "{role}" ("India" OR "{location.split(",")[0]}" OR "Remote")',
        f'site:job-boards.greenhouse.io "{role}" ("India" OR "{location.split(",")[0]}" OR "Remote")',
        f'site:jobs.lever.co "{role}" ("India" OR "{location.split(",")[0]}" OR "Remote")',
    ]
    found = []
    seen = set()

    with DDGS() as ddgs:
        for q in queries:
            try:
                results = ddgs.text(q, max_results=6)
                for r in results:
                    url = r.get("href", "")
                    title = r.get("title", "Angular Role")
                    if not url or url in seen:
                        continue
                    if "greenhouse.io" in url and "/jobs/" in url:
                        seen.add(url)
                        found.append({"title": title, "url": url, "portal": "Greenhouse"})
                    elif "jobs.lever.co" in url and url.count("/") >= 4:
                        seen.add(url)
                        found.append({"title": title, "url": url, "portal": "Lever"})
            except Exception as e:
                add_log(f"Search warning: {str(e)[:70]}")
            if len(found) >= max_results:
                break

    return found[:max_results]


def apply_greenhouse(page, profile: dict) -> str:
    """Auto-fills standard Greenhouse application fields and uploads resume."""
    field_selectors = [
        ("#first_name, input[name*='first_name']", profile["first_name"]),
        ("#last_name, input[name*='last_name']", profile["last_name"]),
        ("#email, input[type='email']", profile["email"]),
        ("#phone, input[type='tel']", profile["phone"]),
        ("input[id*='location'], input[name*='location']", profile["location"]),
        ("input[aria-label*='LinkedIn'], input[name*='linkedin']", profile["linkedin"]),
        ("input[aria-label*='GitHub'], input[name*='github']", profile["github"]),
    ]

    for selector, value in field_selectors:
        if not value:
            continue
        loc = page.locator(selector).first
        if loc.count() > 0 and loc.is_visible():
            try:
                loc.fill(value)
            except Exception:
                pass

    if profile["resume_path"]:
        file_input = page.locator("input[type='file']").first
        if file_input.count() > 0:
            file_input.set_input_files(profile["resume_path"])
            time.sleep(1.5)

    if not profile["auto_submit"]:
        return "Dry-Run Filled"

    submit_btn = page.locator("#submit_app, button[type='submit']:has-text('Submit')").first
    if submit_btn.count() > 0 and submit_btn.is_visible():
        submit_btn.click()
        time.sleep(3)
        body = page.inner_text("body").lower()
        if "thank you" in body or "application has been submitted" in body:
            return "Applied"
        return "Submitted (Check Required Custom Fields)"
    return "Submit Button Not Found"


def apply_lever(page, profile: dict) -> str:
    """Auto-fills standard Lever /apply form and uploads resume."""
    apply_url = page.url.rstrip("/")
    if not apply_url.endswith("/apply"):
        page.goto(f"{apply_url}/apply", wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

    full_name = f"{profile['first_name']} {profile['last_name']}".strip()
    field_selectors = [
        ("input[name='name']", full_name),
        ("input[name='email']", profile["email"]),
        ("input[name='phone']", profile["phone"]),
        ("input[name='location']", profile["location"]),
        ("input[name='urls[LinkedIn]']", profile["linkedin"]),
        ("input[name='urls[GitHub]']", profile["github"]),
    ]

    for selector, value in field_selectors:
        if not value:
            continue
        loc = page.locator(selector).first
        if loc.count() > 0 and loc.is_visible():
            try:
                loc.fill(value)
            except Exception:
                pass

    if profile["resume_path"]:
        file_input = page.locator("input[type='file']").first
        if file_input.count() > 0:
            file_input.set_input_files(profile["resume_path"])
            time.sleep(2)

    if not profile["auto_submit"]:
        return "Dry-Run Filled"

    submit_btn = page.locator("button[type='submit'], #btn-submit").first
    if submit_btn.count() > 0 and submit_btn.is_visible():
        submit_btn.click()
        time.sleep(3)
        body = page.inner_text("body").lower()
        if "thank you" in body or "application submitted" in body:
            return "Applied"
        return "Submitted (Check CAPTCHA/Custom Fields)"
    return "Submit Button Not Found"


def run_worker(search_only: bool = False):
    state["running"] = True
    p = state["profile"]
    applied_urls = load_applied_urls()

    add_log(f"Searching no-login boards (Greenhouse & Lever) for '{p['role']}'...")
    listings = search_no_login_jobs(p["role"], p["location"], max_results=10)
    add_log(f"Discovered {len(listings)} direct career page links.")

    if search_only:
        for item in listings:
            save_job_record(item["title"], item["portal"], item["url"], "Found")
        state["running"] = False
        add_log("Search-only scan complete.")
        return

    if not p["email"] or not p["resume_path"]:
        add_log("Stopped: Please upload your resume PDF and ensure Email is filled.")
        state["running"] = False
        return

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            context = browser.new_context(viewport={"width": 1366, "height": 860})

            for item in listings:
                if not state["running"]:
                    add_log("Stopped by user.")
                    break
                if item["url"] in applied_urls:
                    add_log(f"Skipped (Already processed): {item['title']}")
                    continue

                add_log(f"Opening [{item['portal']}]: {item['title']}")
                page = context.new_page()
                try:
                    page.goto(item["url"], wait_until="domcontentloaded", timeout=25000)
                    time.sleep(random.uniform(1.5, 3.0))

                    if item["portal"] == "Greenhouse":
                        status = apply_greenhouse(page, p)
                    else:
                        status = apply_lever(page, p)

                    if status.startswith("Applied") or status.startswith("Submitted"):
                        state["applied_count"] += 1

                    add_log(f"Result -> {status} | {item['title']}")
                    save_job_record(item["title"], item["portal"], item["url"], status)
                except Exception as e:
                    add_log(f"Error on {item['title']}: {str(e)[:80]}")
                    save_job_record(item["title"], item["portal"], item["url"], "Error")
                finally:
                    page.close()
                    time.sleep(random.uniform(2.0, 3.5))

            browser.close()
    except Exception as e:
        add_log(f"Browser error: {str(e)}")
    finally:
        state["running"] = False
        add_log("Auto-apply cycle finished.")


class ChatRequest(BaseModel):
    message: str


@app.post("/api/chat")
def chat(req: ChatRequest, bg: BackgroundTasks):
    msg = req.message.lower().strip()
    p = state["profile"]

    if "stop" in msg:
        state["running"] = False
        return {"reply": "Stopping the bot after the current job."}

    if "search only" in msg or "find jobs" in msg:
        if state["running"]:
            return {"reply": "Bot is already running. Check live logs below."}
        bg.add_task(run_worker, True)
        return {"reply": f"Scanning Greenhouse & Lever for **{p['role']}** openings (search only)..."}

    if "start" in msg or "apply" in msg:
        if state["running"]:
            return {"reply": "Bot is already running. Check live logs below."}
        if not p["resume_path"] or not p["email"]:
            return {"reply": "Upload your resume PDF and enter your Email above before starting auto-apply."}
        bg.add_task(run_worker, False)
        mode = "Auto-Submit ON" if p["auto_submit"] else "Dry-Run Mode"
        return {"reply": f"Started no-login auto-apply for **{p['role']}** ({mode}). Watching Greenhouse & Lever..."}

    if "status" in msg:
        return {
            "reply": f"Status: {'Running' if state['running'] else 'Idle'} | Applied: {state['applied_count']} | Role: {p['role']} | Email: {p['email'] or 'Not set'}"
        }

    return {
        "reply": "Commands: **'start apply'** (search & auto-apply), **'search only'** (list direct links), **'status'**, or **'stop'**."
    }


@app.get("/api/state")
def get_state():
    return {
        "running": state["running"],
        "applied_count": state["applied_count"],
        "logs": state["logs"],
        "jobs": state["jobs"],
        "profile": state["profile"],
    }
