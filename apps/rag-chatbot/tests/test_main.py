import os

from fastapi.testclient import TestClient

os.environ.setdefault("CHATBOT_WEBHOOK_SECRET", "chatbot-secret")
os.environ.setdefault("TEAMS_WEBHOOK_SECRET", "teams-secret")

import main  # noqa: E402

client = TestClient(main.app)


def test_healthz():
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_chatbot_webhook_question_is_answered(monkeypatch):
    monkeypatch.setattr(main, "answer_question",
                        lambda q: {"answer": f"ans:{q}", "citations": []})
    r = client.post(
        "/webhook/chatbot",
        json={"text": "what is ai?"},
        headers={"X-Webhook-Secret": "chatbot-secret"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["received"] is True
    assert data["source"] == "chatbot"
    assert data["answer"] == "ans:what is ai?"


def test_chatbot_webhook_non_text_payload_echoed():
    r = client.post(
        "/webhook/chatbot",
        json={"event": "ping", "user": "u1"},
        headers={"X-Webhook-Secret": "chatbot-secret"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["payload"] == {"event": "ping", "user": "u1"}


def test_chatbot_webhook_invalid_secret():
    r = client.post(
        "/webhook/chatbot",
        json={"text": "hello"},
        headers={"X-Webhook-Secret": "wrong"},
    )
    assert r.status_code == 401


def test_teams_webhook_non_text_payload_echoed():
    r = client.post(
        "/webhook/teams",
        json={"event": "card", "user": "u1"},
        headers={"X-Webhook-Secret": "teams-secret"},
    )
    assert r.status_code == 200
    assert r.json()["source"] == "teams"


def test_teams_webhook_missing_secret():
    r = client.post("/webhook/teams", json={"event": "card"})
    assert r.status_code == 401
