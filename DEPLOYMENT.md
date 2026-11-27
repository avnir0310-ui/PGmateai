# Deploying PGmate AI to the Cloud

PGmate AI is ready to deploy on **Streamlit Community Cloud**, **Render**, or any **Docker** host (Google Cloud Run, Railway, Fly.io).

> **Important note on secrets:** Never upload or commit `.env` (it is already excluded by `.gitignore`). Configure `LLM_API_KEY` and other settings directly in your cloud host's Secrets / Environment Variables panel.

---

## Option A: Streamlit Community Cloud (Fastest & Free)

1. **Create a GitHub repository** (e.g., `PGmateAI`).
   - If you have Git installed:
     ```powershell
     cd "C:\Users\avnir\.gemini\antigravity\scratch\PGmateAI"
     git init
     git add .
     git commit -m "Initial PGmate AI Phase 1"
     git branch -M main
     git remote add origin https://github.com/<your-username>/PGmateAI.git
     git push -u origin main
     ```
   - **No Git installed?** On GitHub, create a new empty repository, click **"uploading an existing file"**, and upload the contents of `PGmateAI` (excluding `.env` and `data/pgmate.db`).
2. Go to [https://share.streamlit.io](https://share.streamlit.io) and sign in with GitHub.
3. Click **Create app → Yup, I have an app**:
   - **Repository:** `<your-username>/PGmateAI`
   - **Branch:** `main`
   - **Main file path:** `app.py`
4. Click **Advanced settings → Secrets** and optionally add:
   ```toml
   LLM_API_KEY = "your_api_key_here"
   LLM_PROVIDER = "gemini"
   LLM_MODEL = "gemini-3.5-flash"
   CURRENCY_SYMBOL = "₹"
   ```
5. Click **Deploy!** Your live URL will be ready in ~1–2 minutes.

> **Local Windows run command:** `python -m streamlit run app.py`

---

## Option B: Render (One-Click Blueprint)

1. Push the `PGmateAI` folder to a GitHub repository.
2. Go to [https://dashboard.render.com](https://dashboard.render.com) → **New → Blueprint**.
3. Connect your `PGmateAI` repository — Render automatically reads `render.yaml`.
4. Enter `LLM_API_KEY` when prompted (or leave blank until Phase 7) and click **Apply**.

---

## Option C: Docker (Local / Cloud Run / Railway / Fly.io)

Build and run the container:

```bash
docker build -t pgmate-ai .
docker run -p 8501:8501 -e LLM_API_KEY="your_api_key_here" pgmate-ai
```

Open `http://localhost:8501`.

---

## Database Persistence Note

Phase 1 uses SQLite (`data/pgmate.db`) for zero-setup simplicity. On free cloud tiers with ephemeral storage (Streamlit Cloud / Render Free), SQLite data resets when the container restarts or redeploys. For persistent production storage, attach a persistent disk (Render) or switch to PostgreSQL in Phase 9.
