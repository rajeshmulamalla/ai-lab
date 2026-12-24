import hmac
import os

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI(title="ai-lab request receiver")

CHATBOT_WEBHOOK_SECRET = os.getenv("CHATBOT_WEBHOOK_SECRET", "")
TEAMS_WEBHOOK_SECRET = os.getenv("TEAMS_WEBHOOK_SECRET", "")


def _validate_secret(expected: str, provided: str | None) -> None:
    """Raise 401 unless the expected webhook secret is set and matches."""
    if not expected or not provided:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    if not hmac.compare_digest(expected, provided):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.post("/webhook/chatbot")
async def chatbot_webhook(request: Request, x_webhook_secret: str = Header(default=None)):
    _validate_secret(CHATBOT_WEBHOOK_SECRET, x_webhook_secret)
    body = await request.json()
    return {"received": True, "source": "chatbot", "payload": body}


@app.post("/webhook/teams")
async def teams_webhook(request: Request, x_webhook_secret: str = Header(default=None)):
    _validate_secret(TEAMS_WEBHOOK_SECRET, x_webhook_secret)
    body = await request.json()
    return {"received": True, "source": "teams", "payload": body}
