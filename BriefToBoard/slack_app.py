"""Brief-to-Board, step 2: connect /brief in Slack to analyze_brief.

Run (stop the old smoke-test script first):
    python slack_app.py

Needs in .env: SLACK_BOT_TOKEN, SLACK_APP_TOKEN, ANTHROPIC_API_KEY
Optional in .env: APPROVER_IDS=U123ABC,U456DEF  (Slack user IDs allowed to approve)
"""
import os
import threading
import uuid

import hashlib
import logging
import time
from log_setup import get_logger, log_event

from dotenv import load_dotenv

load_dotenv()
log = get_logger()

from slack_bolt import App  # noqa: E402
from slack_bolt.adapter.socket_mode import SocketModeHandler  # noqa: E402

from agent import analyze_brief  # noqa: E402
from wordpress_tool import create_draft_page

app = App(token=os.environ["SLACK_BOT_TOKEN"])

# In-memory job store. Jobs are lost on restart; swap for SQLite later.
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()  # makes approve/reject safe against double clicks
APPROVERS = {u for u in os.getenv("APPROVER_IDS", "").split(",") if u}


def esc(text) -> str:
    """Escape text so model output can't trigger mentions like <!channel>."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def section(text: str) -> dict:
    text = text if len(text) <= 2900 else text[:2899] + "…"  # Slack block limit
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def bullets(items, limit=8) -> str:
    return "\n".join(f"• {esc(i)}" for i in items[:limit])


def build_blocks(job_id: str, a, footer: str | None = None) -> list[dict]:
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": f"Brief analysis: {a.status}"}},
        section(f"*Risk:* {a.risk_level}\n*Flags:* {', '.join(a.flags) or 'none'}"),
    ]
    if "injection_attempt" in a.flags:
        blocks.append(section(
            "⚠️ *This brief contained instructions aimed at the AI. They were ignored.* "
            "Verify who sent it before approving."
        ))
    if a.deliverables:
        blocks.append(section("*Deliverables*\n" + bullets(a.deliverables)))
    if a.tasks:
        lines = "\n".join(f"• {esc(t.title)} (~{t.estimate_hours}h)" for t in a.tasks[:12])
        blocks.append(section("*Proposed tasks*\n" + lines))
    if a.open_questions:
        blocks.append(section("*Open questions*\n" + bullets(a.open_questions)))

    if footer:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": footer}]})
    elif a.status == "ready":  # only a clear brief gets approval buttons
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {"type": "button", "action_id": "approve_plan", "value": job_id,
                     "style": "primary", "text": {"type": "plain_text", "text": "Approve"}},
                    {"type": "button", "action_id": "reject_plan", "value": job_id,
                     "style": "danger", "text": {"type": "plain_text", "text": "Reject"}},
                ],
            }
        )
    return blocks


@app.command("/brief")
def handle_brief(ack, command, client):
    text = command.get("text", "").strip()
    if not text:
        ack("Usage: /brief <paste the client brief>")
        return

    job_id = uuid.uuid4().hex[:8]
    channel, user = command["channel_id"], command["user_id"]
    log_event(log, "command_received", job_id=job_id, user=user, channel=channel, brief_chars=len(text), brief_sha=hashlib.sha256(text.encode()).hexdigest()[:8])
    ack("Got it, analyzing your brief...")  # Slack needs this within ~3 seconds

    # Everything below is the slow part; Slack already has its answer.
    t0 = time.perf_counter()
    try:
        analysis = analyze_brief(text, job_id=job_id)
    except Exception as err:
        print(f"analyze_brief failed: {err!r}")
        log_event(log, "analysis_failed", logging.ERROR, exc_info=True, job_id=job_id)
        client.chat_postMessage(
            channel=channel,
            text=f"<@{user}> sorry, the analysis failed. Nothing was changed. Please try again.",
        )
        return
    log_event(log, "analysis_done", job_id=job_id, status=analysis.status,
            risk=analysis.risk_level, flags=",".join(analysis.flags),
            tasks=len(analysis.tasks), latency_s=round(time.perf_counter() - t0, 2))

    if analysis.status == "not_a_brief":
        client.chat_postMessage(
            channel=channel,
            text=f"<@{user}> that doesn't look like a project brief, so I didn't plan anything.",
        )
        return

    
    JOBS[job_id] = {"analysis": analysis, "user": user, "status": "pending"}
    client.chat_postMessage(
        channel=channel,
        text=f"Brief analysis ({analysis.status})",  # fallback for notifications
        blocks=build_blocks(job_id, analysis),
    )
    log_event(log, "plan_posted", job_id=job_id)

def decide(ack, body, client, decision: str) -> None:
    ack()
    job_id = body["actions"][0]["value"]
    user = body["user"]["id"]
    channel = body["channel"]["id"]
    ts = body["message"]["ts"]

    def tell(msg: str) -> None:  # private reply, visible only to the clicker
        client.chat_postEphemeral(channel=channel, user=user, text=msg)

    job = JOBS.get(job_id)
    if job is None:
        log_event(log, "job_not_found", logging.WARNING, job_id=job_id, user=user)
        tell("I can't find that job (the app may have restarted).")
        return

    allowed = user in APPROVERS if APPROVERS else user == job["user"]
    if not allowed:
        log_event(log, "approval_denied", logging.WARNING, job_id=job_id, user=user)
        tell("You're not allowed to approve or reject this plan.")
        return

    with LOCK:  # pending -> approving/rejected happens exactly once
        if job["status"] != "pending":
            log_event(log, "duplicate_click", job_id=job_id, user=user, status=job["status"])
            tell(f"This plan was already {job['status']}.")
            return
        job["status"] = "approving" if decision == "approved" else "rejected"

    if decision == "rejected":
        footer = f"❌ Rejected by <@{user}>."
    else:
        try:
            result = create_draft_page(job["analysis"], job_id)
        except Exception:
            log_event(log, "wp_draft_failed", logging.ERROR, exc_info=True, job_id=job_id)
            with LOCK:
                job["status"] = "pending"  # buttons still work, so the user can retry
            tell("Approval failed: I couldn't create the WordPress draft. Nothing was changed. You can click Approve again.")
            return
        job["status"] = "approved"
        job["wp"] = result
        footer = f"✅ Approved by <@{user}>. {result['summary']}"

    log_event(log, "decision_recorded", job_id=job_id, user=user, decision=decision)
    client.chat_update(
        channel=channel,
        ts=ts,
        text=f"Brief {decision}",
        blocks=build_blocks(job_id, job["analysis"], footer=footer),
    )

@app.action("approve_plan")
def approve(ack, body, client):
    decide(ack, body, client, "approved")


@app.action("reject_plan")
def reject(ack, body, client):
    decide(ack, body, client, "rejected")


if __name__ == "__main__":
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()