"""
Browser Manager using Playwright.
Provides per-chat browser contexts.
"""
import asyncio
import base64
from typing import Dict, Any, Optional
from playwright.async_api import async_playwright, BrowserContext, Page
from loguru import logger


class BrowserManager:
    def __init__(self, headless: bool = True):
        self.headless = headless
        self._playwright = None
        self._browser = None
        self._contexts: Dict[str, BrowserContext] = {}
        self._pages: Dict[str, Page] = {}
        self._lock = asyncio.Lock()

    async def _ensure_browser(self):
        if self._browser is None:
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(headless=self.headless)
            logger.info("Browser launched")

    async def get_or_create_context(self, chat_id: str) -> BrowserContext:
        await self._ensure_browser()
        async with self._lock:
            if chat_id not in self._contexts:
                ctx = await self._browser.new_context(
                    viewport={"width": 1280, "height": 720},
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                )
                self._contexts[chat_id] = ctx
                self._pages[chat_id] = await ctx.new_page()
                logger.info(f"Browser context created for {chat_id}")
            return self._contexts[chat_id]

    async def action(self, chat_id: str, action: str, params: Dict[str, Any]) -> Dict[str, Any]:
        ctx = await self.get_or_create_context(chat_id)
        page = self._pages.get(chat_id)
        if not page:
            raise RuntimeError("No page found for chat")

        if action == "navigate":
            url = params.get("url", "about:blank")
            await page.goto(url, wait_until="domcontentloaded")
            return {"url": page.url, "title": await page.title()}

        elif action == "click":
            selector = params["selector"]
            await page.click(selector)
            return {"status": "clicked", "selector": selector}

        elif action == "type":
            selector = params["selector"]
            text = params["text"]
            await page.fill(selector, text)
            return {"status": "typed", "selector": selector}

        elif action == "screenshot":
            path = params.get("path")
            full_page = params.get("full_page", False)
            if path:
                await page.screenshot(path=path, full_page=full_page)
                return {"status": "screenshot_saved", "path": path}
            else:
                data = await page.screenshot(full_page=full_page)
                b64 = base64.b64encode(data).decode()
                return {"status": "screenshot", "base64": b64}

        elif action == "scroll":
            direction = params.get("direction", "down")
            amount = params.get("amount", 500)
            if direction == "down":
                await page.evaluate(f"window.scrollBy(0, {amount})")
            else:
                await page.evaluate(f"window.scrollBy(0, -{amount})")
            return {"status": "scrolled", "direction": direction}

        elif action == "get_text":
            text = await page.evaluate("() => document.body.innerText")
            return {"text": text}

        elif action == "get_html":
            html = await page.content()
            return {"html": html}

        elif action == "evaluate":
            script = params["script"]
            result = await page.evaluate(script)
            return {"result": result}

        elif action == "wait_for_selector":
            selector = params["selector"]
            timeout = params.get("timeout", 30000)
            await page.wait_for_selector(selector, timeout=timeout)
            return {"status": "found", "selector": selector}

        else:
            raise ValueError(f"Unknown browser action: {action}")

    async def close(self, chat_id: str):
        async with self._lock:
            page = self._pages.pop(chat_id, None)
            ctx = self._contexts.pop(chat_id, None)
            if page:
                await page.close()
            if ctx:
                await ctx.close()
            logger.info(f"Browser context closed for {chat_id}")

    async def close_all(self):
        for chat_id in list(self._pages.keys()):
            await self.close(chat_id)
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        logger.info("Browser fully closed")
