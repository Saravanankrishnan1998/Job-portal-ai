# Angular No-Login Auto-Apply Chatbot

A self-hosted FastAPI + Playwright web chatbot that parses your PDF resume and searches no-login Greenhouse and Lever career pages for **Angular Developer** roles.

## Repository Contents
- `app.py` – FastAPI backend, PDF resume parser, DuckDuckGo job search, and Playwright form filler.
- `static/index.html` – Web chatbot dashboard and live status/log viewer.
- `requirements.txt` – Python dependencies.
- `Dockerfile` – Container setup using the official Playwright Python image.
- `render.yaml` – Render Blueprint configuration for 1-click deployment.
- `.gitignore` – Prevents local resumes, logs, and virtual environments from being committed.

## Run Locally
```bash
pip install -r requirements.txt
playwright install chromium
uvicorn app:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in your browser.

## Push to GitHub
```bash
git init
git add .
git commit -m "Initial commit: Angular Auto-Apply Chatbot"
git branch -M main
git remote add origin https://github.com/<your-username>/angular-job-bot.git
git push -u origin main
```

## Deploy on Render
1. Push this repository to a **private** GitHub repo.
2. Go to [Render](https://render.com) -> **New** -> **Blueprint** (or **Web Service**).
3. Connect your GitHub repository and deploy (Docker and `render.yaml` are detected automatically).
