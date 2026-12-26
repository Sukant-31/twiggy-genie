"""Tests run on a small hand-made catalogue and a throwaway SQLite file, through the real HTTP server."""
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

_dir = tempfile.mkdtemp()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
os.environ.update(
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_dir}/test.db"), JWT_SECRET="test-secret-" * 4,
    DATA_DIR=str(Path(__file__).parent / "fixtures"), MCP_URL=f"http://127.0.0.1:{PORT}/mcp",
    GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="",
)

import httpx2 as httpx  # noqa: E402
import pytest  # noqa: E402
import uvicorn  # noqa: E402

from app import security  # noqa: E402
from app.main import app  # noqa: E402

BASE = f"http://127.0.0.1:{PORT}"


@pytest.fixture(scope="session", autouse=True)
def server():
    instance = uvicorn.Server(uvicorn.Config(app, port=PORT, log_level="warning"))
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    while not instance.started:
        time.sleep(0.02)
    yield
    instance.should_exit = True
    thread.join(5)


@pytest.fixture(autouse=True)
def no_rate_limits():
    security._hits.clear()


def token_for(diet="nonveg", allergens=(), city="Bengaluru", budget=500) -> str:
    response = httpx.post(f"{BASE}/api/eval/token", json={
        "diet": diet, "allergens": list(allergens), "city": city, "budget": budget})
    assert response.status_code == 200, response.text
    return response.json()["token"]


class Web:
    """The web API as one user."""

    def __init__(self, token: str):
        self.token = token
        self.http = httpx.Client(base_url=BASE, headers={"Authorization": f"Bearer {token}"})

    def __call__(self, method: str, path: str, **json):
        return self.http.request(method, f"/api{path}", json=json or None)

    def add(self, dish_id: str, quantity: int = 1, **more):
        return self("POST", "/cart/items", dish_id=dish_id, quantity=quantity, **more)
