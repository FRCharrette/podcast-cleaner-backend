import os
import re
import io
import tempfile
import uuid
from typing import List, Tuple

from flask import Flask, request, jsonify, send_file
from faster_whisper import WhisperModel
from pydub import AudioSegment
import imageio_ffmpeg

# Ensure a static ffmpeg binary is available in PATH for pydub & faster-whisper
_ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
os.environ["PATH"] = os.path.dirname(_ffmpeg_path) + os.pathsep + os.environ.get("PATH", "")

# Config
MODEL_SIZE = os.getenv("MODEL_SIZE", "small")   # tiny / base / small / medium (CPU-friendly: tiny/base/small)
COMPUTE_TYPE = os.getenv("COMPUTE_TYPE", "int8") # int8 / int8_float16 / int16 / float32
LANG = os.getenv("LANG", "fr")                   # default language
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "120"))

# Initialize model once at startup
model = WhisperModel(MODEL_SIZE, device="cpu", compute_type=COMPUTE_TYPE)

# --- Ad detection rules (basic heuristic) ---
AD_KEYWORDS = [
    r"\bsponsorisé\b", r"\bsponsor\b", r"\bpartenaire\b", r"\bpublicit[é|e]\b", r"\bpub\b",
    r"\bcode promo\b", r"\boffre\b", r"\bpromotion\b", r"\bréservez\b", r"\brendez-vous sur\b",
    r"\b[\w-]+\.(fr|com|io|net|org)\b", r"\butilisez le code\b", r"\bprésenté par\b",
    r"\bhôtel officiel\b", r"\bmerci à\b"
]
AD_REGEX = re.compile("|".join(AD_KEYWORDS), re.IGNORECASE)

# Merge overlapping or close ranges

def merge_ranges(ranges: List[Tuple[float, float]], gap: float = 1.0) -> List[Tuple[float, float]]:
    if not ranges:
        return []
    ranges = sorted(ranges)
    merged = [list(ranges[0])]
    for s, e in ranges[1:]:
        if s <= merged[-1][1] + gap:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def detect_ads(segments: List[dict], total_dur: float) -> List[Tuple[float, float]]:
    """Return list of (start, end) in seconds to remove.
    Heuristics:
      - keyword match => mark
      - prefer pre/post-roll (first/last 150s)
      - pad each block lightly to avoid abrupt cuts
    """
    PAD = 0.35  # seconds
    CANDIDATE = []
    for seg in segments:
        s, e, text = seg["start"], seg["end"], seg["text"]
        if AD_REGEX.search(text or ""):
            CANDIDATE.append((max(0.0, s-PAD), min(total_dur, e+PAD)))

    # If nothing matched by keywords, try generic pre/post-roll windows (music/intros often)
    if not CANDIDATE:
        # Take leading block if before 45s with low lexical content (very short lines, branding style)
        head = [seg for seg in segments if seg["end"] <= 45]
        if head and sum(len(seg["text"].split()) for seg in head) <= 25:
            CANDIDATE.append((0.0, max(seg["end"] for seg in head)))
        # Tail heuristic: last 45s if lots of CTA words
        tail = [seg for seg in segments if seg["start"] >= max(0.0, total_dur-60)]
        if any(AD_REGEX.search(seg["text"]) for seg in tail):
            CANDIDATE.append((min(seg["start"] for seg in tail), total_dur))

    return merge_ranges(CANDIDATE, gap=0.75)


def transcribe(path: str, language: str = LANG):
    # Word/segment timestamps are returned by faster-whisper
    segments, info = model.transcribe(path, language=language, vad_filter=True, vad_parameters=dict(min_silence_duration_ms=500))
    out = []
    total = 0.0
    for s in segments:
        out.append({"start": float(s.start), "end": float(s.end), "text": s.text.strip()})
        total = max(total, float(s.end))
    return out, total


def cut_audio(input_path: str, remove_spans: List[Tuple[float, float]]):
    audio = AudioSegment.from_file(input_path)
    keep_ranges = []
    cur = 0.0
    # Build complement ranges
    for s, e in remove_spans:
        if s > cur:
            keep_ranges.append((cur, s))
        cur = max(cur, e)
    dur = audio.duration_seconds
    if cur < dur:
        keep_ranges.append((cur, dur))

    # Stitch together
    pieces = []
    for s, e in keep_ranges:
        pieces.append(audio[int(s*1000):int(e*1000)])
    if not pieces:
        # If everything would be cut, return original to avoid empty file
        return audio
    return sum(pieces)


app = Flask(__name__)

@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_SIZE, "compute": COMPUTE_TYPE}


@app.post("/transcribe")
def transcribe_and_clean():
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded under 'file'"}), 400
    f = request.files["file"]

    # Size guard
    f.seek(0, io.SEEK_END)
    size_mb = f.tell() / (1024*1024)
    f.seek(0)
    if size_mb > MAX_FILE_MB:
        return jsonify({"error": f"File too large: {size_mb:.1f} MB > {MAX_FILE_MB} MB"}), 413

    # Persist to temp
    suffix = os.path.splitext(f.filename or "upload.mp3")[1] or ".mp3"
    with tempfile.TemporaryDirectory() as td:
        in_path = os.path.join(td, f"in_{uuid.uuid4().hex}{suffix}")
        out_path = os.path.join(td, f"out_{uuid.uuid4().hex}.mp3")
        f.save(in_path)

        # Transcribe
        segs, total = transcribe(in_path, language=request.form.get("language", LANG))

        # Detect ad spans
        to_remove = detect_ads(segs, total)

        # Cut audio
        cleaned = cut_audio(in_path, to_remove)
        cleaned.export(out_path, format="mp3", bitrate="128k")

        # Optional: return JSON debug if requested
        if request.args.get("debug") == "1":
            return jsonify({
                "duration": total,
                "segments": segs,
                "remove": to_remove
            })

        # Return file
        return send_file(out_path, as_attachment=True, download_name="cleaned.mp3", mimetype="audio/mpeg")


if __name__ == "__main__":
    # For local testing
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")))