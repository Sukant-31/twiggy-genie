"""POST /api/transcribe: login, size and type limits, rate limits, no-speech handling. Groq is faked."""
import types

import httpx2 as httpx
import pytest

from app import transcribe
from app.config import settings
from .conftest import BASE, token_for


class FakeGroq:
    """Stands in for httpx inside app.transcribe and records what would have been sent."""

    HTTPError = httpx.HTTPError
    Timeout = httpx.Timeout

    def __init__(self, status=200, body=None):
        self.status, self.body, self.sent = status, body, []

    def post(self, url, **kwargs):
        self.sent.append((url, kwargs))
        body = self.body if self.body is not None else {
            "text": " Something spicy under 300.", "segments": [{"text": " Something spicy under 300.", "no_speech_prob": 0.01}]}
        return types.SimpleNamespace(status_code=self.status, json=lambda: body)


@pytest.fixture
def groq(monkeypatch):
    fake = FakeGroq()
    monkeypatch.setattr(transcribe, "httpx", fake)
    monkeypatch.setattr(settings, "groq_api_key", "test-key-not-real")
    return fake


def post(audio=b"\x1aE\xdf\xa3 fake webm", kind="audio/webm;codecs=opus", token=None, **headers):
    token = token or token_for()
    return httpx.post(f"{BASE}/api/transcribe", content=audio,
                      headers={"Content-Type": kind, "Authorization": f"Bearer {token}", **headers})


def test_returns_only_the_text_and_sends_the_key_only_to_groq(groq):
    response = post()
    assert response.status_code == 200
    assert response.json() == {"text": "Something spicy under 300."}
    assert "test-key-not-real" not in response.text
    url, sent = groq.sent[0]
    assert url == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert sent["data"]["model"] == "whisper-large-v3-turbo"
    assert sent["files"]["file"][0] == "clip.webm" and sent["files"]["file"][2] == "audio/webm"


def test_needs_login(groq):
    response = httpx.post(f"{BASE}/api/transcribe", content=b"abc", headers={"Content-Type": "audio/webm"})
    assert response.status_code == 401 and not groq.sent


def test_refuses_a_large_recording_before_calling_groq(groq):
    response = post(audio=b"x" * (transcribe.MAX_BYTES + 1))
    assert response.status_code == 413 and not groq.sent


def test_refuses_a_large_recording_sent_without_a_length(groq):
    token = token_for()

    def chunks():
        for _ in range(20):
            yield b"x" * 100_000

    response = httpx.post(f"{BASE}/api/transcribe", content=chunks(),
                          headers={"Content-Type": "audio/webm", "Authorization": f"Bearer {token}"})
    assert response.status_code == 413 and not groq.sent


def test_refuses_what_is_not_audio(groq):
    assert post(kind="application/json").status_code == 415 and not groq.sent


def test_empty_or_silent_recordings_say_nothing_was_heard(groq):
    assert post(audio=b"").status_code == 422
    groq.body = {"text": " Thank you.", "segments": [{"text": " Thank you.", "no_speech_prob": 0.93}]}
    response = post()
    assert response.status_code == 422 and "didn't hear" in response.json()["detail"]


def test_a_user_is_rate_limited(groq):
    token = token_for()
    codes = [post(token=token).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 200, 429]
    assert "Wait a minute" in post(token=token).json()["detail"]
    assert len(groq.sent) == 4


def test_all_users_together_stay_under_groqs_free_limit(groq):
    codes = [post().status_code for _ in range(9)]  # nine different users
    assert codes.count(200) == 8 and codes[-1] == 429


def test_groq_rate_limit_becomes_a_clear_429(groq):
    groq.status, groq.body = 429, {"error": {"message": "Rate limit reached"}}
    response = post()
    assert response.status_code == 429 and "busy" in response.json()["detail"]


def test_without_a_key_voice_is_off(groq, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "")
    assert post().status_code == 503 and not groq.sent


def test_a_spoken_yes_is_just_a_chat_message():
    """The transcript goes to /api/chat like typed text; the agent has no voice path that could skip its checks."""
    import inspect

    from app import agent, routes
    assert "transcribe" not in inspect.getsource(agent)
    assert "agent" not in inspect.getsource(routes.transcribe_clip)
