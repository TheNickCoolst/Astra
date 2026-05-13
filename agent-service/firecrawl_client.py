"""
Firecrawl local client with fallback direct scraping.
"""
import httpx
from typing import List, Dict, Any
from loguru import logger


class FirecrawlClient:
    def __init__(self, base_url: str = "http://localhost:3002"):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=60.0)

    async def scrape(self, url: str, formats: List[str] = None) -> Dict[str, Any]:
        formats = formats or ["markdown"]
        payload = {"url": url, "formats": formats}
        try:
            resp = await self.client.post(f"{self.base_url}/v1/scrape", json=payload)
            resp.raise_for_status()
            data = resp.json()
            logger.info(f"Firecrawled {url}")
            return data
        except Exception as e:
            logger.warning(f"Firecrawl failed ({e}), falling back to direct scrape")
            return await self._fallback_scrape(url)

    async def _fallback_scrape(self, url: str) -> Dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                resp = await client.get(url, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                })
                resp.raise_for_status()
                html = resp.text
                # Simple title extraction
                title = ""
                if "<title>" in html:
                    title = html.split("<title>")[1].split("</title>")[0]
                return {
                    "url": url,
                    "title": title,
                    "markdown": f"# {title}\n\n{html[:12000]}",
                    "fallback": True,
                }
        except Exception as e2:
            return {"error": str(e2), "url": url}

    async def crawl(self, url: str, limit: int = 10) -> Dict[str, Any]:
        payload = {"url": url, "limit": limit}
        try:
            resp = await self.client.post(f"{self.base_url}/v1/crawl", json=payload)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.warning(f"Firecrawl crawl failed ({e})")
            return {"error": str(e)}

    async def search(self, query: str) -> Dict[str, Any]:
        payload = {"query": query}
        try:
            resp = await self.client.post(f"{self.base_url}/v1/search", json=payload)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.warning(f"Firecrawl search failed ({e})")
            return {"error": str(e)}

    async def close(self):
        await self.client.aclose()
