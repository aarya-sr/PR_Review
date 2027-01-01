import httpx

from app import config


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=config.GITHUB_API_URL,
        headers={
            "Authorization": f"Bearer {config.GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        timeout=30,
    )


async def get_pr(repo: str, number: int) -> dict:
    async with _client() as client:
        response = await client.get(
            f"/repos/{repo}/pulls/{number}"
        )
        response.raise_for_status()
        return response.json()


async def get_files(repo: str, number: int) -> list[dict]:
    files = []
    page = 1

    async with _client() as client:
        while True:
            response = await client.get(
                f"/repos/{repo}/pulls/{number}/files",
                params={
                    "per_page": 100,
                    "page": page
                }
            )

            response.raise_for_status()
            batch = response.json()
            files.extend(batch)

            if len(batch) < 100:
                return files

            page += 1


async def post_comment(repo: str, number: int, body: str) -> None:
    async with _client() as client:
        response = await client.post(
            f"/repos/{repo}/issues/{number}/comments",
            json={"body": body}
        )
        response.raise_for_status()
