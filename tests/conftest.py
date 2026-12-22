import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from jarvis.app import create_app  # noqa: E402

TOKEN = "test-token-123"
HEADERS = {"X-Jarvis-Token": TOKEN}


def offline_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)
    return httpx.MockTransport(handler)


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path, token=TOKEN,
                     ollama_transport=offline_transport(),
                     weather_transport=offline_transport())
    with TestClient(app) as c:
        c.headers.update(HEADERS)
        yield c


@pytest.fixture()
def app(tmp_path):
    return create_app(data_dir=tmp_path, token=TOKEN,
                      ollama_transport=offline_transport(),
                      weather_transport=offline_transport())
