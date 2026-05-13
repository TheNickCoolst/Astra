"""
Astra Function: Agent Bridge
Connects Astra WebUI to the external Agent Service.
Install via Astra Admin > Functions > Create Function.
"""
import os
import json
import requests
from typing import Optional
from pydantic import BaseModel, Field

class Pipe:
    class Valves(BaseModel):
        AGENT_SERVICE_URL: str = Field(default="http://agent-service:8081")
        OPENROUTER_MODEL: str = Field(default="openai/gpt-4o")
        ENABLE_BROWSER: bool = Field(default=True)
        ENABLE_SANDBOX: bool = Field(default=True)
        ENABLE_FIRECRAWL: bool = Field(default=True)
        DEFAULT_SKILLS: str = Field(default="calculator,web_search")
        USE_PARALLEL_AGENTS: bool = Field(default=True)

    def __init__(self):
        self.type = "manifold"
        self.id = "astra-agent"
        self.name = "Astra Agent"
        self.valves = self.Valves()

    def pipes(self):
        # List models from agent service via OpenRouter
        try:
            resp = requests.get(f"{self.valves.AGENT_SERVICE_URL}/models", timeout=10)
            resp.raise_for_status()
            models = resp.json().get("models", [])
            return [
                {"id": m["id"], "name": m.get("name", m["id"])}
                for m in models
            ]
        except Exception:
            # fallback
            return [
                {"id": "openai/gpt-4o", "name": "GPT-4o"},
                {"id": "anthropic/claude-3.5-sonnet", "name": "Claude 3.5 Sonnet"},
                {"id": "google/gemini-pro", "name": "Gemini Pro"},
            ]

    def pipe(self, body: dict, __user__: Optional[dict] = None):
        messages = body.get("messages", [])
        if not messages:
            return "No messages"

        last_user_msg = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                last_user_msg = m.get("content", "")
                break

        chat_id = body.get("chat_id", body.get("id", "default"))
        model = body.get("model", self.valves.OPENROUTER_MODEL).replace("astra-agent.", "")

        # Use parallel agents if enabled
        if self.valves.USE_PARALLEL_AGENTS:
            payload = {
                "message": last_user_msg,
                "model": model,
                "system_prompt": None,
                "max_subtasks": 4,
                "stream_thinking": True,
                "context": {"user": __user__},
            }
            endpoint = "/chat/parallel"
        else:
            payload = {
                "chat_id": chat_id,
                "message": last_user_msg,
                "model": model,
                "system_prompt": None,
                "skills": [s.strip() for s in self.valves.DEFAULT_SKILLS.split(",") if s.strip()],
                "enable_browser": self.valves.ENABLE_BROWSER,
                "enable_sandbox": self.valves.ENABLE_SANDBOX,
                "enable_firecrawl": self.valves.ENABLE_FIRECRAWL,
                "context": {"user": __user__},
            }
            endpoint = "/chat"

        try:
            resp = requests.post(
                f"{self.valves.AGENT_SERVICE_URL}{endpoint}",
                json=payload,
                timeout=300,
            )
            resp.raise_for_status()
            data = resp.json()
            
            if self.valves.USE_PARALLEL_AGENTS:
                answer = data.get("response", "No response")
                tasks = data.get("tasks", [])
                if tasks:
                    task_summary = "\n\n**Astra Parallel Agents:**\n" + "\n".join(
                        f"- **{t.get('agent_name')}**: {t.get('status')}"
                        for t in tasks
                    )
                    answer += task_summary
            else:
                answer = data.get("response", "No response")
                steps = data.get("steps", [])
                if steps:
                    step_summary = "\n\n**Agent Steps:**\n" + "\n".join(
                        f"- Step {s.get('step')}: `{s.get('tool')}` -> {json.dumps(s.get('result', ''))[:200]}"
                        for s in steps
                    )
                    answer += step_summary
            return answer
        except Exception as e:
            return f"Astra agent service error: {e}"

# Required for Astra native tool integration
def run_pipeline(user_message: str, model_id: str, messages: list, body: dict):
    pipe = Pipe()
    pipe.valves = pipe.Valves()
    return pipe.pipe(body)
