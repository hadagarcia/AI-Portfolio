"""Brief-to-Board, step 3: the first write action (a WordPress draft page).

Design rules:
- The model never calls this. Only our code does, and only after a human approves.
- The status is hard-coded to "draft". Nothing in this module can publish.
- DRY_RUN defaults to true: nothing is sent unless DRY_RUN=false is set in .env.

Needs in .env: WP_BASE_URL, WP_USER, WP_APP_PASSWORD   (and DRY_RUN=false to really write)

Smoke test (no Slack involved):
    python wordpress_tool.py
"""
import html
import logging
import os

import httpx
from dotenv import load_dotenv

from log_setup import get_logger, log_event

load_dotenv()
log = get_logger()


def is_dry_run() -> bool:
    return os.getenv("DRY_RUN", "true").strip().lower() != "false"


def build_content(analysis) -> str:
    """Render the analysis as simple HTML. Everything is escaped; model text is untrusted."""

    def ul(items) -> str:
        return "<ul>" + "".join(f"<li>{html.escape(str(i))}</li>" for i in items) + "</ul>"

    parts = [
        f"<p><strong>Status:</strong> {html.escape(analysis.status)} | "
        f"<strong>Risk:</strong> {html.escape(analysis.risk_level)}</p>"
    ]
    if analysis.flags:
        parts.append("<p><strong>Flags:</strong> " + html.escape(", ".join(analysis.flags)) + "</p>")
    if analysis.deliverables:
        parts += ["<h2>Deliverables</h2>", ul(analysis.deliverables)]
    if analysis.tasks:
        parts += ["<h2>Proposed tasks</h2>",
                  ul(f"{t.title} (~{t.estimate_hours}h)" for t in analysis.tasks)]
    if analysis.open_questions:
        parts += ["<h2>Open questions</h2>", ul(analysis.open_questions)]
    return "\n".join(parts)


def create_draft_page(analysis, job_id: str) -> dict:
    """Create a DRAFT page in WordPress. Raises on any HTTP error."""
    payload = {
        "title": f"[Draft] Project plan {job_id}",
        "content": build_content(analysis),
        "status": "draft",  # hard-coded on purpose: the agent can never publish
    }

    if is_dry_run():
        log_event(log, "wp_dry_run", job_id=job_id, content_chars=len(payload["content"]))
        return {"dry_run": True, "summary": "Dry run: no WordPress page was created."}

    base = os.environ["WP_BASE_URL"].rstrip("/")
    resp = httpx.post(
        f"{base}/wp-json/wp/v2/pages",
        json=payload,
        auth=(os.environ["WP_USER"], os.environ["WP_APP_PASSWORD"]),
        timeout=15,
    )
    resp.raise_for_status()
    post_id = resp.json()["id"]
    edit_url = f"{base}/wp-admin/post.php?post={post_id}&action=edit"
    log_event(log, "wp_draft_created", job_id=job_id, post_id=post_id)
    return {
        "dry_run": False,
        "post_id": post_id,
        "edit_url": edit_url,
        "summary": f"Draft page created: <{edit_url}|open in WordPress>",
    }


if __name__ == "__main__":
    from agent import Analysis, Task

    demo = Analysis(
        is_project_brief=True,
        status="ready",
        risk_level="low",
        deliverables=["Services page with 6 items", "Booking button"],
        tasks=[Task(title="Build services page", estimate_hours=4)],
        open_questions=["Where should the booking button link to?"],
    )
    print(f"DRY_RUN is {'ON' if is_dry_run() else 'OFF'}")
    print(create_draft_page(demo, "demo0001"))
