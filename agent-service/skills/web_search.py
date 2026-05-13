"""
Web Search skill using Firecrawl search.
"""
import httpx

async def run(query: str, firecrawl_url: str = "http://firecrawl:3002") -> dict:
    async with httpx.AsyncClient() as client:
        resp = await client.post(f"{firecrawl_url}/v1/search", json={"query": query})
        resp.raise_for_status()
        return resp.json()
