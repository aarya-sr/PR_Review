"""Background worker: takes a job from Redis and reviews the pull request."""

import json
import logging

from arq import Retry
from arq.connections import RedisSettings

from app import config, db, github
from app.diff import annotate
from app.graph import gate, review_graph


log = logging.getLogger("worker")

MAX_TRIES = 3


def render(
    findings: list[dict],
    skipped: list[str],
    failed: list[str]
) -> str:

    lines = ["## AI PR review", ""]

    if not findings:
        lines.append("No issues found by the agents that ran.")

    for f in findings:
        lines.append(
            f"- **{f['severity'].upper()}** "
            f"`{f['file']}:{f['line']}` {f['title']} "
            f"_({f['agent']}, confidence {f['confidence']:.2f})_"
        )

        lines.append(
            f"   {' '.join(f['rationale'].split())}"
        )

    if failed:
        lines += [
            "",
            f"Incomplete: these agents failed: {', '.join(failed)}."
        ]

    if skipped:
        lines += [
            "",
            f"Not reviewed (no text diff): {', '.join(skipped)}"
        ]

    # Prevent AI output from triggering GitHub mentions.
    return "\n".join(lines).replace("@", "@\u200b")[:60000]


async def finish(
    review_id: int,
    status: str,
    reason: str
) -> None:

    await db.query(
        "UPDATE reviews SET status = %s, reason = %s WHERE id = %s",
        (status, reason, review_id)
    )

    await db.log_event(
        review_id,
        "system",
        status,
        detail=reason
    )


async def process(
    review_id: int,
    repo: str,
    number: int,
    sha: str
) -> None:

    pr = await github.get_pr(repo, number)

    if pr["head"]["sha"] != sha:
        return await finish(
            review_id,
            "superseded",
            "A newer commit was pushed"
        )

    changed = pr["additions"] + pr["deletions"]

    if changed > config.MAX_CHANGED_LINES:

        await github.post_comment(
            repo,
            number,
            f"AI review skipped: {changed} changed lines is over "
            f"the limit of {config.MAX_CHANGED_LINES}. "
            "Please split this PR."
        )

        return await finish(
            review_id,
            "refused",
            "Too large"
        )

    diff_text, added, skipped = annotate(
        await github.get_files(repo, number)
    )

    if not added:
        return await finish(
            review_id,
            "refused",
            "No text changes to review"
        )

    result = await review_graph.ainvoke({
        "diff_text": diff_text,
        "added": added,
        "raw": [],
        "usage": [],
    })

    for usage in result["usage"]:
        await db.log_event(review_id, **usage)

    failed = [
        u["agent"]
        for u in result["usage"]
        if u["action"] == "failed"
    ]

    status, reason = gate(
        result["findings"],
        result["confidence"],
        failed
    )

    body = render(
        result["findings"],
        skipped,
        failed
    )

    await db.query(
        "UPDATE reviews SET findings = %s, confidence = %s, "
        "body = %s WHERE id = %s",
        (
            json.dumps(result["findings"]),
            result["confidence"],
            body,
            review_id
        )
    )

    if status == "posted":
        await github.post_comment(repo, number, body)

    await finish(review_id, status, reason)


async def review_pr(
    ctx: dict,
    repo: str,
    number: int,
    sha: str
) -> None:

    rows = await db.query(
        "INSERT INTO reviews "
        "(repo, pr_number, head_sha, status) "
        "VALUES (%s, %s, %s, 'running') "
        "ON CONFLICT (repo, pr_number, head_sha) "
        "DO UPDATE SET status = 'running' "
        "WHERE reviews.status IN ('running', 'failed') "
        "RETURNING id",
        (repo, number, sha)
    )

    if not rows:
        return

    review_id = rows[0]["id"]

    try:
        await process(review_id, repo, number, sha)

    except Exception as error:
        log.exception("Review %s failed", review_id)

        if ctx["job_try"] < MAX_TRIES:
            raise Retry(defer=ctx["job_try"] * 20)

        await finish(
            review_id,
            "failed",
            f"{type(error).__name__}: {error}"[:500]
        )


async def startup(ctx: dict) -> None:
    await db.init()


class WorkerSettings:
    functions = [review_pr]

    on_startup = startup

    redis_settings = RedisSettings.from_dsn(
        config.REDIS_URL
    )

    max_tries = MAX_TRIES
    job_timeout = 900
    keep_result = 0
