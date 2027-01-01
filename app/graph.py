import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from app import agents, config


RANK = {
    "low": 0,
    "medium": 1,
    "high": 2,
    "critical": 3,
}


class State(TypedDict):
    diff_text: str
    added: dict[str, set[int]]
    raw: Annotated[list[dict], operator.add]
    usage: Annotated[list[dict], operator.add]
    findings: list[dict]
    confidence: float


def specialist(name: str):
    async def node(state: State) -> dict:
        findings, usage = await agents.run_agent(
            name,
            state["diff_text"]
        )

        return {
            "raw": findings,
            "usage": [usage],
        }

    return node


def aggregate(state: State) -> dict:
    best = {}

    for finding in state["raw"]:

        # Only accept findings on lines added in this PR.
        if finding["line"] not in state["added"].get(
            finding["file"], set()
        ):
            continue

        key = (finding["file"], finding["line"])
        old = best.get(key)

        if not old or (
            RANK[finding["severity"]],
            finding["confidence"]
        ) > (
            RANK[old["severity"]],
            old["confidence"]
        ):
            best[key] = finding

    findings = sorted(
        best.values(),
        key=lambda f: -RANK[f["severity"]]
    )

    confidence = (
        sum(f["confidence"] for f in findings) / len(findings)
        if findings else 1.0
    )

    return {
        "findings": findings,
        "confidence": confidence,
    }


def gate(
    findings: list[dict],
    confidence: float,
    failed: list[str]
) -> tuple[str, str]:

    if failed:
        return "pending", f"Agents failed: {', '.join(failed)}"

    if any(f["severity"] == "critical" for f in findings):
        return "pending", "Critical finding detected"

    if confidence < config.CONFIDENCE_THRESHOLD:
        return "pending", "Low confidence"

    return "posted", "Passed the review gate"


def build():
    graph = StateGraph(State)

    graph.add_node("aggregate", aggregate)

    for name in agents.AGENTS:
        graph.add_node(name, specialist(name))
        graph.add_edge(START, name)

    graph.add_edge(
        list(agents.AGENTS),
        "aggregate"
    )

    graph.add_edge("aggregate", END)

    return graph.compile()


review_graph = build()
