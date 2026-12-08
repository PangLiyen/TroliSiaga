import json

import pytest
from fastapi.testclient import TestClient

from app import chat
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TROLI_DB", str(tmp_path / "chat.db"))
    monkeypatch.delenv("CODEBUDDY_API_KEY", raising=False)
    chat._recent.clear()
    with TestClient(app) as test_client:
        assert test_client.post("/api/demo/reset").status_code == 200
        yield test_client


def ask(client, question="What is short?"):
    return client.post("/api/chat", json={"question": question})


def test_without_a_key_it_says_so(client):
    assert client.get("/api/chat").json() == {"configured": False}
    response = ask(client)
    assert response.status_code == 503
    assert "not set up" in response.json()["detail"]


def test_sends_stock_but_no_staff_names(client, monkeypatch):
    monkeypatch.setenv("CODEBUDDY_API_KEY", "test")
    client.post("/api/usage", json={"item": "adrenaline", "location": "ED", "who": "Zainab"})
    sent = []

    async def fake(text):
        sent.append(text)
        return "answer"

    monkeypatch.setattr(chat, "_run", fake)
    assert ask(client).json() == {"answer": "answer"}
    assert "adrenaline" in sent[0]
    assert "Zainab" not in sent[0]
    data = json.loads(sent[0].split("\n")[1])
    assert set(data["trolleys"]) == {"ED", "WARD5A", "ICU"}


def test_failure_hides_details_and_limit_applies(client, monkeypatch):
    monkeypatch.setenv("CODEBUDDY_API_KEY", "test")

    async def broken(text):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(chat, "_run", broken)
    response = ask(client)
    assert response.status_code == 503
    assert "secret" not in response.text
    monkeypatch.setattr(chat, "MAX_PER_HOUR", 1)
    assert ask(client).status_code == 429


def test_agent_gets_no_tools(client, monkeypatch):
    monkeypatch.setenv("CODEBUDDY_API_KEY", "test")
    seen = {}

    async def fake_query(*, prompt, options):
        seen["options"] = options
        yield chat.AssistantMessage(content=[chat.TextBlock(text="ok")], model="m")

    monkeypatch.setattr(chat, "query", fake_query)
    assert ask(client).json() == {"answer": "ok"}
    assert seen["options"].tools == []
    assert seen["options"].mcp_servers == {}
    assert seen["options"].setting_sources == []
