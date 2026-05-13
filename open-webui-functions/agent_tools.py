"""
Agent Bridge Tool for OpenWebUI Backend
Drop this into open-webui/backend/open_webui/tools/agent_bridge.py
and register it in __init__.py if needed.

Exposes agent tools: sandbox_exec, browser_navigate, browser_screenshot,
firecrawl_scrape, skill_run.
"""
import os
import json
import httpx
from typing import Optional

from open_webui.utils.tools import tool

AGENT_URL = os.getenv("AGENT_SERVICE_URL", "http://agent-service:8081")


async def _agent_post(endpoint: str, payload: dict) -> dict:
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(f"{AGENT_URL}{endpoint}", json=payload)
        resp.raise_for_status()
        return resp.json()


@tool
def sandbox_exec(chat_id: str, command: str) -> str:
    """Execute a bash command in the chat's ephemeral Ubuntu sandbox."""
    import asyncio
    result = asyncio.run(_agent_post("/sandbox/exec", {"chat_id": chat_id, "command": command, "timeout": 60}))
    return json.dumps(result.get("output", {}), indent=2)


@tool
def browser_navigate(chat_id: str, url: str) -> str:
    """Navigate the browser to a URL for this chat."""
    import asyncio
    result = asyncio.run(_agent_post("/browser/action", {"chat_id": chat_id, "action": "navigate", "params": {"url": url}}))
    return json.dumps(result.get("result", {}), indent=2)


@tool
def browser_screenshot(chat_id: str) -> str:
    """Take a screenshot of the current browser page. Returns base64 PNG."""
    import asyncio
    result = asyncio.run(_agent_post("/browser/action", {"chat_id": chat_id, "action": "screenshot", "params": {}}))
    return json.dumps(result.get("result", {}), indent=2)


@tool
def browser_get_text(chat_id: str) -> str:
    """Extract visible text from the current browser page."""
    import asyncio
    result = asyncio.run(_agent_post("/browser/action", {"chat_id": chat_id, "action": "get_text", "params": {}}))
    return json.dumps(result.get("result", {}), indent=2)


@tool
def firecrawl_scrape(url: str) -> str:
    """Scrape a URL with Firecrawl and return markdown/content."""
    import asyncio
    result = asyncio.run(_agent_post("/firecrawl/scrape", {"url": url, "formats": ["markdown"]}))
    return json.dumps(result.get("data", {}), indent=2)


@tool
def skill_run(name: str, **kwargs) -> str:
    """Run an installed skill by name with provided arguments."""
    import asyncio
    payload = {"chat_id": kwargs.get("chat_id", "default"), "action": "skill_run", "params": {"name": name, **kwargs}}
    result = asyncio.run(_agent_post("/chat", payload))
    return json.dumps(result.get("response", ""), indent=2)
