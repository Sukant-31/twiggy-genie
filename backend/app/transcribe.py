"""Speech to text for browsers without speech recognition (Firefox, Zen).

The browser records a short clip and posts it here; the server sends it to Groq's Whisper with the server's key and
returns only the text. The audio lives in memory for the length of the request: it is never written, logged or kept.
The text then goes through /api/chat like a typed message, so a spoken "yes" follows the same rules as a typed one.
"""
import logging
import time

import httpx2 as httpx
from fastapi import HTTPException

from .config import settings
from .security import _hits

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MODEL = "whisper-large-v3-turbo"  # Groq's cheapest, fastest Whisper; multilingual, so Hinglish works
MAX_BYTES = 1_000_000  # 30 s of browser Opus audio is about 120-500 KB
FILE_NAMES = {"audio/webm": "clip.webm", "audio/ogg": "clip.ogg", "audio/mp4": "clip.mp4", "audio/wav": "clip.wav"}
# Groq's free tier allows 10 requests a minute and 100 a day for the whole key, so stay under that for everyone together,
# and give one user at most a few clips a minute.
LIMITS = [("user", 60, 4), ("all", 60, 8), ("all", 24 * 3600, 90)]
NO_SPEECH = 0.6  # Whisper invents words ("Thank you.") for silence; trust its own no-speech score instead


def _take(user_id: str) -> None:
    """Counts one clip against every limit, or refuses without counting any."""
    now = time.monotonic()
    queues = []
    for who, window, most in LIMITS:
        hits = _hits[f"transcribe:{who}:{window}:{user_id if who == 'user' else ''}"]
        while hits and now - hits[0] > window:
            hits.popleft()
        if len(hits) >= most:
            raise HTTPException(429, "Voice is busy right now. Wait a minute and try again, or type your message.")
        queues.append(hits)
    for hits in queues:
        hits.append(now)


def media_type(content_type: str) -> str:
    kind = content_type.split(";")[0].strip().lower()
    if kind not in FILE_NAMES:
        raise HTTPException(415, "Send the recording as webm, ogg, mp4 or wav audio")
    return kind


def transcribe(audio: bytes, kind: str, user_id: str) -> str:
    if not settings.groq_api_key:
        raise HTTPException(503, "Voice input is not set up on this server. Type your message instead.")
    if not audio:
        raise HTTPException(422, "I didn't hear anything. Try again, a little closer to the mic.")
    _take(user_id)
    try:
        response = httpx.post(
            GROQ_URL, timeout=httpx.Timeout(30, connect=10),
            headers={"Authorization": f"Bearer {settings.groq_api_key}"},
            files={"file": (FILE_NAMES[kind], audio, kind)},
            data={"model": MODEL, "response_format": "verbose_json", "temperature": "0",
                  "prompt": "Ordering food in India: dosa, idli, paneer, biryani, thali, under 300 rupees, make it two, yes."},
        )
    except httpx.HTTPError as error:
        log.warning("transcription failed: %s", type(error).__name__)
        raise HTTPException(503, "Voice input is unavailable right now. Type your message instead.") from None
    if response.status_code == 429:
        raise HTTPException(429, "Voice is busy right now. Wait a minute and try again, or type your message.")
    if response.status_code != 200:
        # Only the status is logged: Groq's error text can quote the request.
        log.warning("transcription failed: Groq answered %s", response.status_code)
        if response.status_code == 400:
            raise HTTPException(422, "That recording couldn't be read. Try again.")
        raise HTTPException(503, "Voice input is unavailable right now. Type your message instead.")
    result = response.json()
    segments = result.get("segments") or []
    heard = [s for s in segments if s.get("no_speech_prob", 0) < NO_SPEECH] if segments else [result]
    text = " ".join(s.get("text", "").strip() for s in heard).strip()
    if not text:
        raise HTTPException(422, "I didn't hear anything. Try again, a little closer to the mic.")
    return text[:1000]
