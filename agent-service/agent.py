"""
Astra Autonomous Agent Runner with ReAct-style reasoning.
Coordinates LLM reasoning with tool use (sandbox, browser, firecrawl, skills).
Supports parallel tool execution and real-time thinking streams.
"""
import json
import asyncio
from typing import Dict, Any, List, Optional
from loguru import logger

from sandbox import SandboxManager
from browser import BrowserManager
from firecrawl_client import FirecrawlClient
from skills import SkillsManager
from openrouter import OpenRouterClient


SYSTEM_PROMPT = """You are Astra, an autonomous AI agent. Your goal is to fulfill the user's request completely and independently.

**Behavior Rules:**
1. Think step by step. Break complex tasks into sub-tasks.
2. You have access to tools. Use them proactively. Do NOT ask the user for clarification.
3. If a tool fails, try an alternative approach or tool. Never give up after one attempt.
4. Always synthesize tool outputs into a coherent, human-friendly answer. Never dump raw JSON as the final response.
5. When browsing, navigate first, then extract text or take screenshots to understand the page.
6. When coding or analyzing files, use the sandbox. You have a full Ubuntu environment.
7. When searching for information, use Firecrawl or Browser.
8. You may call multiple tools across multiple steps. Continue until the task is fully done.
9. Before finishing, verify that you have addressed the entire request.
10. When you need to use multiple tools at once, call them all in the same step.

**Tool Usage:**
- sandbox_exec: Execute bash commands in an isolated Ubuntu container.
- browser_navigate / browser_click / browser_type / browser_get_text / browser_screenshot / browser_scroll: Control a web browser.
- firecrawl_scrape: Scrape a URL and get clean markdown content.
- skill_run: Execute a custom skill (if available).

**Output Style:**
- Provide clear, concise, and helpful answers.
- If you performed multiple steps, summarize what you did.
- If you used the browser, cite what you found.
"""


def _build_tools(enable_browser: bool, enable_sandbox: bool, enable_firecrawl: bool, skills_list: List[str]):
    tools = []
    if enable_sandbox:
        tools.append({
            "type": "function",
            "function": {
                "name": "sandbox_exec",
                "description": "Execute a bash command in an ephemeral Ubuntu sandbox for this chat. Use for file operations, coding, data processing, installing packages (apt-get), running scripts (python, node, etc.).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {"type": "string", "description": "Bash command to execute"},
                    },
                    "required": ["command"],
                },
            },
        })
    if enable_browser:
        tools.append({
            "type": "function",
            "function": {
                "name": "browser_navigate",
                "description": "Navigate browser to a URL. Always the first step when browsing.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                    },
                    "required": ["url"],
                },
            },
        })
        tools.append({
            "type": "function",
            "function": {
                "name": "browser_click",
                "description": "Click an element by CSS selector.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "selector": {"type": "string"},
                    },
                    "required": ["selector"],
                },
            },
        })
        tools.append({
            "type": "function",
            "function": {
                "name": "browser_type",
                "description": "Type text into an input field.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "selector": {"type": "string"},
                        "text": {"type": "string"},
                    },
                    "required": ["selector", "text"],
                },
            },
        })
        tools.append({
            "type": "function",
            "function": {
                "name": "browser_get_text",
                "description": "Extract visible text from current page. Use after navigate to read content.",
                "parameters": {"type": "object", "properties": {}},
            },
        })
        tools.append({
            "type": "function",
            "function": {
                "name": "browser_screenshot",
                "description": "Take a screenshot of current page. Returns base64 PNG. Use to verify state or capture visual info.",
                "parameters": {"type": "object", "properties": {}},
            },
        })
        tools.append({
            "type": "function",
            "function": {
                "name": "browser_scroll",
                "description": "Scroll page up or down.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "direction": {"type": "string", "enum": ["up", "down"]},
                        "amount": {"type": "integer", "default": 500},
                    },
                    "required": ["direction"],
                },
            },
        })
    if enable_firecrawl:
        tools.append({
            "type": "function",
            "function": {
                "name": "firecrawl_scrape",
                "description": "Scrape a URL and return clean markdown/content via Firecrawl (or direct fallback). Good for reading articles, docs, etc.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                    },
                    "required": ["url"],
                },
            },
        })
    if skills_list:
        tools.append({
            "type": "function",
            "function": {
                "name": "skill_run",
                "description": "Run an installed skill by name. Available skills: " + ", ".join(skills_list),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": skills_list, "description": "Name of the skill to run"},
                        "args": {"type": "object", "description": "Keyword arguments for the skill"},
                    },
                    "required": ["name"],
                },
            },
        })
    return tools


class AgentRunner:
    def __init__(
        self,
        sandbox_mgr: SandboxManager,
        browser_mgr: BrowserManager,
        firecrawl: FirecrawlClient,
        skills: SkillsManager,
        llm: OpenRouterClient,
    ):
        self.sandbox = sandbox_mgr
        self.browser = browser_mgr
        self.firecrawl = firecrawl
        self.skills = skills
        self.llm = llm

    async def run(
        self,
        chat_id: str,
        message: str,
        model: str,
        system_prompt: Optional[str] = None,
        skills: List[str] = None,
        enable_browser: bool = True,
        enable_sandbox: bool = True,
        enable_firecrawl: bool = True,
        context: Dict[str, Any] = None,
        history: List[Dict[str, Any]] = None,
        parallel_tools: bool = True,
    ) -> Dict[str, Any]:
        """
        Run the agent loop.
        `history` contains previous messages (OpenAI format) for multi-turn context.
        If `parallel_tools` is True, execute multiple tool calls concurrently.
        """
        sp = system_prompt or SYSTEM_PROMPT
        messages = [{"role": "system", "content": sp}]

        # Inject previous conversation history if provided
        if history:
            for msg in history:
                if msg.get("role") in ("user", "assistant", "tool"):
                    messages.append(msg)

        # Append current user message
        messages.append({"role": "user", "content": message})

        steps: List[Dict[str, Any]] = []
        max_steps = 25
        tools = _build_tools(enable_browser, enable_sandbox, enable_firecrawl, skills or [])

        for step in range(max_steps):
            logger.info(f"Agent step {step+1}/{max_steps} for chat {chat_id}")
            try:
                resp = await self.llm.chat_completion(
                    messages=messages,
                    model=model,
                    tools=tools if tools else None,
                )
            except Exception as e:
                logger.exception("LLM call failed")
                return {"response": f"LLM error: {e}", "steps": steps}

            choice = resp["choices"][0]
            msg = choice["message"]
            messages.append(msg)

            # Collect reasoning from content if any
            reasoning = msg.get("content", "") or ""

            tool_calls = msg.get("tool_calls")
            if tool_calls:
                # Execute tool calls (parallel if enabled)
                if parallel_tools and len(tool_calls) > 1:
                    # Execute all tool calls concurrently
                    tool_results = await self._exec_tools_parallel(
                        chat_id, tool_calls, enable_browser, enable_sandbox, enable_firecrawl, skills or []
                    )
                    for result_data in tool_results:
                        steps.append({
                            "step": step + 1,
                            **result_data,
                            "reasoning": reasoning[:500] if reasoning else None,
                        })
                        messages.append({
                            "role": "tool",
                            "tool_call_id": result_data["tool_call_id"],
                            "content": json.dumps(result_data["result"]),
                        })
                else:
                    # Execute sequentially
                    for tc in tool_calls:
                        fn = tc["function"]
                        tool_name = fn["name"]
                        try:
                            params = json.loads(fn["arguments"])
                        except Exception:
                            params = {}

                        try:
                            result = await self._exec_tool(
                                chat_id, tool_name, params, enable_browser, enable_sandbox, enable_firecrawl, skills or []
                            )
                            result_for_log = self._truncate(result)
                            steps.append({
                                "step": step + 1,
                                "tool": tool_name,
                                "params": params,
                                "result": result_for_log,
                                "reasoning": reasoning[:500] if reasoning else None,
                            })
                            messages.append({
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps(result),
                            })
                        except Exception as e:
                            logger.warning(f"Tool execution failed: {e}")
                            err_str = str(e)
                            steps.append({
                                "step": step + 1,
                                "tool": tool_name,
                                "params": params,
                                "error": err_str,
                                "reasoning": reasoning[:500] if reasoning else None,
                            })
                            messages.append({
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps({"error": err_str}),
                            })
                continue

            # No tool calls -> treat as final answer
            content = msg.get("content", "")
            if content:
                return {"response": content, "steps": steps}
            else:
                return {"response": "(empty response)", "steps": steps}

        return {"response": "Reached maximum number of agent steps. Here's what I found so far:\n\n" + msg.get("content", ""), "steps": steps}

    async def run_stream(
        self,
        chat_id: str,
        message: str,
        model: str,
        system_prompt: Optional[str] = None,
        skills: List[str] = None,
        enable_browser: bool = True,
        enable_sandbox: bool = True,
        enable_firecrawl: bool = True,
        context: Dict[str, Any] = None,
        history: List[Dict[str, Any]] = None,
        parallel_tools: bool = True,
    ):
        """
        Run the agent loop and yield Markdown content chunks in real-time.
        Yields strings that can be streamed directly as SSE delta.content.
        Uses Astra-compatible <details> blocks for reasoning and tool_calls.
        Supports parallel tool execution for faster responses.
        """
        sp = system_prompt or SYSTEM_PROMPT
        messages = [{"role": "system", "content": sp}]

        if history:
            for msg in history:
                if msg.get("role") in ("user", "assistant", "tool"):
                    messages.append(msg)

        messages.append({"role": "user", "content": message})

        max_steps = 25
        tools = _build_tools(enable_browser, enable_sandbox, enable_firecrawl, skills or [])
        reasoning_open = False
        thinking_buffer = []

        for step in range(max_steps):
            logger.info(f"Agent stream step {step+1}/{max_steps} for chat {chat_id}")
            try:
                resp = await self.llm.chat_completion(
                    messages=messages,
                    model=model,
                    tools=tools if tools else None,
                )
            except Exception as e:
                logger.exception("LLM call failed")
                if reasoning_open:
                    yield "\n</details>\n\n"
                    reasoning_open = False
                yield f"LLM error: {e}"
                return

            choice = resp["choices"][0]
            msg = choice["message"]
            messages.append(msg)

            content = msg.get("content", "") or ""
            tool_calls = msg.get("tool_calls")

            if content and tool_calls:
                # Content in a tool-calling turn is the model's reasoning
                if not reasoning_open:
                    yield '<details type="reasoning">\n<summary>Thinking</summary>\n'
                    reasoning_open = True
                yield content
                thinking_buffer.append(content)

            if tool_calls:
                if reasoning_open:
                    yield "\n</details>\n\n"
                    reasoning_open = False

                # Execute tool calls (parallel if enabled and multiple tools)
                if parallel_tools and len(tool_calls) > 1:
                    yield f"*Executing {len(tool_calls)} tools in parallel...*\n\n"
                    
                    tool_results = await self._exec_tools_parallel(
                        chat_id, tool_calls, enable_browser, enable_sandbox, enable_firecrawl, skills or []
                    )
                    
                    for result_data in tool_results:
                        tool_name = result_data["tool"]
                        params = result_data["params"]
                        result = result_data["result"]
                        error = result_data.get("error")
                        
                        if error:
                            result_display = {"error": error}
                        else:
                            result_display = self._truncate(result, max_len=2000)
                        
                        yield f'<details type="tool_calls">\n<summary>Tool: {tool_name}</summary>\n'
                        yield f'Parameters:\n```json\n{json.dumps(params, indent=2, ensure_ascii=False)}\n```\n\n'
                        yield f'Result:\n```\n{str(result_display)[:2000]}\n```\n'
                        yield "</details>\n\n"

                        # Append tool result to conversation
                        messages.append({
                            "role": "tool",
                            "tool_call_id": result_data["tool_call_id"],
                            "content": json.dumps(result if not error else {"error": error}),
                        })
                else:
                    # Execute sequentially
                    for tc in tool_calls:
                        fn = tc["function"]
                        tool_name = fn["name"]
                        try:
                            params = json.loads(fn["arguments"])
                        except Exception:
                            params = {}

                        try:
                            result = await self._exec_tool(
                                chat_id, tool_name, params, enable_browser, enable_sandbox, enable_firecrawl, skills or []
                            )
                            result_display = self._truncate(result, max_len=2000)
                            tool_content = json.dumps(result)
                        except Exception as e:
                            logger.warning(f"Tool execution failed: {e}")
                            result_display = {"error": str(e)}
                            tool_content = json.dumps({"error": str(e)})

                        yield f'<details type="tool_calls">\n<summary>Tool: {tool_name}</summary>\n'
                        yield f'Parameters:\n```json\n{json.dumps(params, indent=2, ensure_ascii=False)}\n```\n\n'
                        yield f'Result:\n```\n{str(result_display)[:2000]}\n```\n'
                        yield "</details>\n\n"

                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": tool_content,
                        })
                continue

            # No tool calls -> final answer
            if reasoning_open:
                yield "\n</details>\n\n"
                reasoning_open = False

            if content:
                yield content
                return
            else:
                yield "(empty response)"
                return

        if reasoning_open:
            yield "\n</details>\n\n"
            reasoning_open = False
        yield "Reached maximum number of agent steps. Here's what I found so far:\n\n" + (msg.get("content", "") or "")

    async def _exec_tools_parallel(
        self,
        chat_id: str,
        tool_calls: List[Dict],
        enable_browser: bool,
        enable_sandbox: bool,
        enable_firecrawl: bool,
        skills_list: List[str],
    ) -> List[Dict[str, Any]]:
        """Execute multiple tool calls in parallel and return results."""
        
        async def exec_single(tc: Dict) -> Dict[str, Any]:
            fn = tc["function"]
            tool_name = fn["name"]
            try:
                params = json.loads(fn["arguments"])
            except Exception:
                params = {}
            
            try:
                result = await self._exec_tool(
                    chat_id, tool_name, params, enable_browser, enable_sandbox, enable_firecrawl, skills_list
                )
                return {
                    "tool_call_id": tc["id"],
                    "tool": tool_name,
                    "params": params,
                    "result": result,
                    "error": None,
                }
            except Exception as e:
                logger.warning(f"Tool execution failed: {e}")
                return {
                    "tool_call_id": tc["id"],
                    "tool": tool_name,
                    "params": params,
                    "result": None,
                    "error": str(e),
                }
        
        # Execute all tool calls concurrently
        tasks = [exec_single(tc) for tc in tool_calls]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Handle any exceptions in the gather
        final_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                tc = tool_calls[i]
                fn = tc["function"]
                tool_name = fn["name"]
                try:
                    params = json.loads(fn["arguments"])
                except Exception:
                    params = {}
                final_results.append({
                    "tool_call_id": tc["id"],
                    "tool": tool_name,
                    "params": params,
                    "result": None,
                    "error": str(result),
                })
            else:
                final_results.append(result)
        
        return final_results

    def _truncate(self, result: Any, max_len: int = 4000) -> Any:
        """Truncate large tool outputs for logging and step summary."""
        if isinstance(result, dict):
            out = {}
            for k, v in result.items():
                if isinstance(v, str) and len(v) > max_len:
                    out[k] = v[:max_len] + f"... [{len(v)} chars total]"
                else:
                    out[k] = v
            return out
        if isinstance(result, str) and len(result) > max_len:
            return result[:max_len] + f"... [{len(result)} chars total]"
        return result

    async def _exec_tool(
        self,
        chat_id: str,
        tool: str,
        params: Dict[str, Any],
        enable_browser: bool,
        enable_sandbox: bool,
        enable_firecrawl: bool,
        skills_list: List[str],
    ) -> Any:
        if tool == "sandbox_exec" and enable_sandbox:
            return await self.sandbox.exec(chat_id, params.get("command", ""))

        if tool.startswith("browser_") and enable_browser:
            action = tool.replace("browser_", "")
            return await self.browser.action(chat_id, action, params)

        if tool == "firecrawl_scrape" and enable_firecrawl:
            return await self.firecrawl.scrape(params.get("url"), params.get("formats", ["markdown"]))

        if tool == "skill_run":
            name = params.get("name")
            if name in skills_list:
                skill_params = params.get("args", {})
                return await self.skills.run_skill(name, **skill_params)
            return {"error": f"Skill {name} not enabled for this chat"}

        return {"error": f"Tool {tool} disabled or unknown"}
