import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# SurveyMonkey API base (v3 docs)
SM_BASE = "https://api.surveymonkey.com/v3"

STATE_PATH = Path("state.json")

SURVEYMONKEY_TOKEN = os.getenv("MKGIdImxFYBgyHKOyrFs-P8j7qrDQYhulxdf2e4KB7r.f3YubPguttkWE-v5g84Sah006j4AwBdyngftlZb9lArQFcvpSUNd12c-uYh9GsnvEmKCMCgWuZpaMGlc0GLf")  # Bearer token
GROQ_API_KEY = os.getenv("GROQ_API_KEY")              # Optional but recommended

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")


def load_state() -> Dict[str, Any]:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text())
    return {}


def save_state(state: Dict[str, Any]) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2))


def sm_headers() -> Dict[str, str]:
    if not SURVEYMONKEY_TOKEN:
        raise RuntimeError("Missing SURVEYMONKEY_TOKEN env var")
    return {
        "Authorization": f"Bearer {SURVEYMONKEY_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


class FeedbackIn(BaseModel):
    mood: str = Field(..., description="happy|neutral|angry")
    friction_score: int = Field(..., ge=0, le=100)
    what_happened: str = ""
    page_url: str = ""
    session_seconds: int = 0
    scroll_percent: int = 0
    rage_clicks: int = 0


@app.get("/", response_class=HTMLResponse)
def index():
    return Path("static/index.html").read_text()


@app.get("/widget.js")
def widget_js():
    return Response(Path("static/widget.js").read_text(), media_type="application/javascript")


async def groq_enrich(note: str, mood: str, friction: int) -> Dict[str, str]:
    """
    Uses Groq via OpenAI-compatible client (base_url=https://api.groq.com/openai/v1). :contentReference[oaicite:4]{index=4}
    If GROQ_API_KEY missing, returns basic enrichment.
    """
    if not GROQ_API_KEY:
        # fallback, still demo-ready
        tags = []
        if friction >= 70:
            tags.append("high_friction")
        if "error" in note.lower():
            tags.append("form_error")
        return {
            "summary": "Auto-summary unavailable (no GROQ_API_KEY).",
            "tags": ",".join(tags) or "none",
        }

    from openai import OpenAI

    client = OpenAI(
        api_key=GROQ_API_KEY,
        base_url="https://api.groq.com/openai/v1",
    )

    prompt = f"""
You are labeling invisible UX feedback for product analytics.

Input:
- mood: {mood}
- friction_score: {friction}
- user_note: {note}

Return strict JSON with keys:
- summary: one short sentence (<= 14 words)
- tags: array of 2-5 short tags from: ["rage_clicks","confusing_ui","slow_flow","form_error","pricing_confusion","bug","high_friction","low_friction","happy_path","needs_help","other"]

If note is empty, infer from mood+friction_score.
"""

    # Using Responses API style call works with the OpenAI SDK + Groq base URL (docs show compatibility). :contentReference[oaicite:5]{index=5}
    resp = client.responses.create(
        model="openai/gpt-oss-20b",
        input=prompt,
    )

    # The SDK provides output_text; we'll parse JSON ourselves defensively.
    text = (resp.output_text or "").strip()
    try:
        data = json.loads(text)
        tags = data.get("tags", [])
        if isinstance(tags, list):
            tags = ",".join(tags)
        return {"summary": data.get("summary", ""), "tags": tags or "other"}
    except Exception:
        return {"summary": text[:120], "tags": "other"}


async def sm_create_survey_bundle() -> Dict[str, Any]:
    """
    Creates:
      - Survey (POST /surveys) :contentReference[oaicite:6]{index=6}
      - Page (POST /surveys/{id}/pages)
      - Questions (POST /surveys/{id}/pages/{page_id}/questions)
      - Weblink collector (POST /surveys/{id}/collectors)
    """
    async with httpx.AsyncClient(timeout=30) as client:
        # 1) survey
        r = await client.post(f"{SM_BASE}/surveys", headers=sm_headers(),
                              json={"title": "Ghost Feedback (Invisible UX Demo)"})
        if r.status_code >= 300:
            raise HTTPException(500, {"step": "create_survey", "body": r.text})
        survey_id = r.json()["id"]

        # 2) page
        r = await client.post(f"{SM_BASE}/surveys/{survey_id}/pages", headers=sm_headers(),
                              json={"title": "Session", "position": 1})
        if r.status_code >= 300:
            raise HTTPException(500, {"step": "create_page", "body": r.text})
        page_id = r.json()["id"]

        # 3) questions
        # We keep these as open-ended-like questions (text answers), avoiding choice_id mapping complexity.
        # NOTE: If your account rejects family/subtype, see the quick fix at the bottom.
        q_payloads = [
            {"headings": [{"heading": "Mood (happy/neutral/angry)"}], "position": 1, "family": "open_ended", "subtype": "single"},
            {"headings": [{"heading": "Friction score (0-100)"}], "position": 2, "family": "open_ended", "subtype": "single"},
            {"headings": [{"heading": "Details + AI summary/tags + metadata"}], "position": 3, "family": "open_ended", "subtype": "multi"},
        ]
        question_ids = []
        for i, payload in enumerate(q_payloads, start=1):
            r = await client.post(
                f"{SM_BASE}/surveys/{survey_id}/pages/{page_id}/questions",
                headers=sm_headers(),
                json=payload,
            )
            if r.status_code >= 300:
                raise HTTPException(500, {"step": f"create_question_{i}", "body": r.text})
            question_ids.append(r.json()["id"])

        # 4) collector (weblink)
        r = await client.post(
            f"{SM_BASE}/surveys/{survey_id}/collectors",
            headers=sm_headers(),
            json={"type": "weblink", "name": "Ghost Feedback Collector"},
        )
        if r.status_code >= 300:
            raise HTTPException(500, {"step": "create_collector", "body": r.text})
        collector_id = r.json()["id"]

    return {
        "survey_id": survey_id,
        "page_id": page_id,
        "question_ids": question_ids,
        "collector_id": collector_id,
    }


@app.post("/api/setup")
async def setup():
    """
    Idempotent: creates SurveyMonkey survey+collector once and stores IDs.
    SurveyMonkey docs: POST /surveys creates an empty survey to add pages/questions. :contentReference[oaicite:7]{index=7}
    """
    state = load_state()
    if state.get("collector_id"):
        return {"status": "ok", "state": state}

    bundle = await sm_create_survey_bundle()
    save_state(bundle)
    return {"status": "ok", "state": bundle}


@app.post("/api/feedback")
async def feedback(data: FeedbackIn):
    """
    Creates a SurveyMonkey response via collector endpoint. :contentReference[oaicite:8]{index=8}
    """
    state = load_state()
    if not state.get("collector_id"):
        raise HTTPException(400, "Run POST /api/setup first")

    collector_id = state["collector_id"]
    page_id = state["page_id"]
    q1, q2, q3 = state["question_ids"]

    enrich = await groq_enrich(data.what_happened, data.mood, data.friction_score)

    details_text = "\n".join([
        f"user_note: {data.what_happened}".strip(),
        "",
        f"ai_summary: {enrich.get('summary','')}",
        f"ai_tags: {enrich.get('tags','')}",
        "",
        "--- metadata ---",
        f"url={data.page_url}",
        f"session_seconds={data.session_seconds}",
        f"scroll_percent={data.scroll_percent}",
        f"rage_clicks={data.rage_clicks}",
    ]).strip()

    payload = {
        "response_status": "completed",
        "pages": [
            {
                "id": str(page_id),
                "questions": [
                    {"id": str(q1), "answers": [{"text": data.mood}]},
                    {"id": str(q2), "answers": [{"text": str(data.friction_score)}]},
                    {"id": str(q3), "answers": [{"text": details_text}]},
                ],
            }
        ],
    }

    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            f"{SM_BASE}/collectors/{collector_id}/responses",
            headers=sm_headers(),
            json=payload,
        )
        if r.status_code >= 300:
            raise HTTPException(500, {"step": "submit_response", "body": r.text})

        # SurveyMonkey response object includes analyze_url/edit_url fields per docs. :contentReference[oaicite:9]{index=9}
        return {"status": "ok", "response": r.json()}
