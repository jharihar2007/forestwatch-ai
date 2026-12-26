# ForestWatch AI — Deployment Guide (Free Public HTTPS URL)

Because ForestWatch AI uses **Microsoft Planetary Computer's public Sentinel-2 L2A API**, **no API key is required** for live real satellite imagery after deploying!

## Recommended: Deploy on Render (Free, ~3 minutes)

### Step 1: Push the project to GitHub
Open PowerShell in `C:\Users\User\.gemini\antigravity\scratch\forestwatch-ai`:

```powershell
git init
git add .
git commit -m "Initial ForestWatch AI web release"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/forestwatch-ai.git
git push -u origin main
```

> `.env` and `data/cache/` are already excluded by `.gitignore`, so your local secrets are **never** uploaded.

### Step 2: Deploy on Render
1. Go to https://render.com and sign in with GitHub.
2. Click **New + → Blueprint** (uses `render.yaml` automatically!) — OR **New + → Web Service**:
   - **Repository:** `forestwatch-ai`
   - **Build Command:** `pip install -r requirements-deploy.txt`
   - **Start Command:** `python server.py`
   - **Environment Variables:** `DEMO_MODE=false` (optional: add `GEMINI_API_KEY` or `COPERNICUS_CLIENT_ID`/`SECRET` if desired)
3. Click **Deploy Web Service**.
4. In ~2–3 minutes you'll get a live public link like:
   `https://forestwatch-ai.onrender.com`

## Alternative: Railway
1. Go to https://railway.app → **New Project → Deploy from GitHub Repo**.
2. Railway auto-detects `Procfile` (`web: python server.py`) and injects `PORT` automatically.
3. Add `DEMO_MODE=false` and set build command to `pip install -r requirements-deploy.txt`.
