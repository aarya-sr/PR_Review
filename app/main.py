"""Web API: receives GitHub webhooks and lets a human approve held reviews."""

import hashlib
import hmac
import json
from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app import config, db, github


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not config.WEBHOOK_SECRET or not config.ADMIN_TOKEN:
        raise RuntimeError(
            "Set GITHUB_WEBHOOK_SECRET and ADMIN_TOKEN in .env"
        )

    await db.init()
    app.state.queue = await create_pool(
        RedisSettings.from_dsn(config.REDIS_URL)
    )

    yield

    await app.state.queue.aclose()


app = FastAPI(
    title="PR Review Agents",
    description="Multi-agent AI pull request review system",
    lifespan=lifespan,
)

bearer = HTTPBearer()


def valid_signature(body: bytes, header: str) -> bool:
    expected = "sha256=" + hmac.new(
        config.WEBHOOK_SECRET.encode(),
        body,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(expected, header)


def admin(
    token: HTTPAuthorizationCredentials = Depends(bearer),
) -> None:
    if not hmac.compare_digest(
        token.credentials.encode(),
        config.ADMIN_TOKEN.encode(),
    ):
        raise HTTPException(401, "Wrong admin token")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/webhook", status_code=202)
async def webhook(request: Request):
    body = await request.body()

    if not valid_signature(
        body,
        request.headers.get("X-Hub-Signature-256", ""),
    ):
        raise HTTPException(401, "Bad signature")

    if request.headers.get("X-GitHub-Event") != "pull_request":
        return {"ignored": "not a pull_request event"}

    try:
        event = json.loads(body)
        pr = event["pull_request"]
        action = event["action"]
    except (json.JSONDecodeError, KeyError, TypeError):
        raise HTTPException(400, "Invalid webhook payload")

    if action not in (
        "opened",
        "synchronize",
        "reopened",
        "ready_for_review",
    ) or pr.get("draft"):
        return {"ignored": action}

    delivery = request.headers.get("X-GitHub-Delivery")

    if not delivery:
        raise HTTPException(400, "Missing delivery ID")

    repo = event["repository"]["full_name"]
    number = pr["number"]
    sha = pr["head"]["sha"]

    new = await db.query(
        "INSERT INTO deliveries (delivery_id) "
        "VALUES (%s) ON CONFLICT DO NOTHING "
        "RETURNING delivery_id",
        (delivery,),
    )

    if not new:
        failed = await db.query(
            "SELECT 1 FROM reviews "
            "WHERE repo = %s AND pr_number = %s "
            "AND head_sha = %s AND status = 'failed'",
            (repo, number, sha),
        )

        if not failed:
            return {"ignored": "duplicate delivery"}

    try:
        await request.app.state.queue.enqueue_job(
            "review_pr",
            repo,
            number,
            sha,
            _job_id=f"{repo}#{number}@{sha}",
        )

    except Exception:
        await db.query(
            "DELETE FROM deliveries WHERE delivery_id = %s",
            (delivery,),
        )
        raise

    return {"queued": True}


@app.get("/approvals", dependencies=[Depends(admin)])
async def approvals():
    return await db.query(
        "SELECT * FROM reviews "
        "WHERE status = 'pending' ORDER BY id"
    )


async def claim(review_id: int, new_status: str) -> dict:
    """Move a pending review to a new status so it can only be decided once."""

    rows = await db.query(
        "UPDATE reviews SET status = %s "
        "WHERE id = %s AND status = 'pending' "
        "RETURNING *",
        (new_status, review_id),
    )

    if not rows:
        raise HTTPException(409, "This review is not pending")

    return rows[0]


@app.post(
    "/approvals/{review_id}/approve",
    dependencies=[Depends(admin)],
)
async def approve(review_id: int):
    review = await claim(review_id, "posting")

    try:
        pr = await github.get_pr(
            review["repo"],
            review["pr_number"],
        )

        if pr["head"]["sha"] != review["head_sha"]:
            status = "superseded"
        else:
            await github.post_comment(
                review["repo"],
                review["pr_number"],
                review["body"],
            )
            status = "posted"

    except Exception:
        await db.query(
            "UPDATE reviews SET status = 'pending' WHERE id = %s",
            (review_id,),
        )
        raise

    await db.query(
        "UPDATE reviews SET status = %s WHERE id = %s",
        (status, review_id),
    )

    await db.log_event(review_id, "human", status)

    return {"status": status}


@app.post(
    "/approvals/{review_id}/reject",
    dependencies=[Depends(admin)],
)
async def reject(review_id: int):
    await claim(review_id, "rejected")

    await db.log_event(
        review_id,
        "human",
        "rejected",
    )

    return {"status": "rejected"}


@app.get("/stats", dependencies=[Depends(admin)])
async def stats():
    return await db.query(
        "SELECT agent, "
        "count(*) AS runs, "
        "count(*) FILTER (WHERE action = 'failed') AS failures, "
        "sum(input_tokens) AS input_tokens, "
        "sum(output_tokens) AS output_tokens, "
        "round(avg(duration_ms)) AS avg_ms "
        "FROM agent_events "
        "WHERE agent NOT IN ('system', 'human') "
        "GROUP BY agent ORDER BY agent"
    )
