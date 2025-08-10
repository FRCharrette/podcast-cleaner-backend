# Podcast Cleaner – Backend

## Local run

python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python app.py # http://localhost:8000/health

## Deploy on Render (free)

1. Create a new Git repo with these files.
2. Push to GitHub.
3. On https://render.com, create a **New Web Service** from your repo.
4. Render will auto-detect Python. If not, set:
   - Build: `pip install -r requirements.txt`
   - Start: `gunicorn app:app --timeout 600 --workers 1 --threads 2 --bind 0.0.0.0:$PORT`
5. Add environment variables as in `render.yaml`.
6. Visit `https://<your-service>.onrender.com/health` to confirm it's up.

## Frontend hook

In your HTML, POST the `.mp3` to `https://<your-service>.onrender.com/transcribe`.

- Field name: `file`
- Optional form field: `language` (default `fr`)
- Optional query param: `?debug=1` to get JSON with detected segments instead of an mp3 file.

## Notes

- This uses **faster-whisper** with CPU-only `int8` to fit free tiers.
- The ad detection is keyword + position based; refine the word list as you observe your shows.
- If the host blocks (cold starts), be patient or consider a low-cost VPS.
