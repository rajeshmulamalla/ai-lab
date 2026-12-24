import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("CHATBOT_WEBHOOK_SECRET", "chatbot-secret")
os.environ.setdefault("TEAMS_WEBHOOK_SECRET", "teams-secret")

from main import app  # noqa: E402

client = TestClient(app)


def test_healthz():
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_chatbot_webhook_valid_secret():
    r = client.post(
        "/webhook/chatbot",
        json={"text": "hello"},
        headers={"X-Webhook-Secret": "chatbot-secret"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["received"] is True
    assert data["source"] == "chatbot"
    assert data["payload"] == {"text": "hello"}


def test_chatbot_webhook_invalid_secret():
    r = client.post(
        "/webhook/chatbot",
        json={"text": "hello"},
        headers={"X-Webhook-Secret": "wrong"},
    )
    assert r.status_code == 401


def test_teams_webhook_valid_secret():
    r = client.post(
        "/webhook/teams",
        json={"type": "message"},
        headers={"X-Webhook-Secret": "teams-secret"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["source"] == "teams"


def test_teams_webhook_missing_secret():
    r = client.post("/webhook/teams", json={"type": "message"})
    assert r.status_code == 401
