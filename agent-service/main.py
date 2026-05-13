"""
Astra Agent Service
Orchestrates sandboxed execution, browser use, firecrawl, skills, and OpenRouter.
Multi-agent parallel execution with real-time thinking streams.
"""
import os
import uuid
import asyncio
import time
import json
from contextlib import asynccontextmanager
from typing import Optional, Dict, Any, List

from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from loguru import logger

from sandbox import SandboxManager
from browser import BrowserManager
from firecrawl_client import FirecrawlClient
from skills import SkillsManager
from openrouter import OpenRouterClient
from agent import AgentRunner
from parallel_agents import ParallelAgentOrchestrator

# Config
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
FIRECRAWL_API_URL = os.getenv("FIRECRAWL_API_URL", "http://localhost:3002")
SANDBOX_TIMEOUT = int(os.getenv("SANDBOX_TIMEOUT", "3600"))

# Global managers
sandbox_mgr: Optional[SandboxManager] = None
browser_mgr: Optional[BrowserManager] = None
firecrawl_client: Optional[FirecrawlClient] = None
skills_mgr: Optional[SkillsManager] = None
openrouter_client: Optional[OpenRouterClient] = None
agent_runner: Optional[AgentRunner] = None
parallel_orchestrator: Optional[ParallelAgentOrchestrator] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global sandbox_mgr, browser_mgr, firecrawl_client, skills_mgr, openrouter_client, agent_runner, parallel_orchestrator
    logger.info("Starting Astra Agent Service...")
    sandbox_mgr = SandboxManager()
    browser_mgr = BrowserManager()
    firecrawl_client = FirecrawlClient(base_url=FIRECRAWL_API_URL)
    skills_mgr = SkillsManager(skills_dir="/app/skills")
    openrouter_client = OpenRouterClient(api_key=OPENROUTER_API_KEY)
    agent_runner = AgentRunner(
        sandbox_mgr=sandbox_mgr,
        browser_mgr=browser_mgr,
        firecrawl=firecrawl_client,
        skills=skills_mgr,
        llm=openrouter_client,
    )
    parallel_orchestrator = ParallelAgentOrchestrator(agent_runner)
    yield
    logger.info("Shutting down Astra Agent Service...")
    if sandbox_mgr:
        await sandbox_mgr.cleanup_all()
    if browser_mgr:
        await browser_mgr.close_all()


app = FastAPI(
    title="Astra Agent Service",
    description="Multi-agent AI system with sandboxed execution, browser use, and real-time thinking streams.",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- Pydantic Models ----

class ChatRequest(BaseModel):
    chat_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    message: str
    model: str = Field(default="openai/gpt-4o")
    system_prompt: Optional[str] = None
    skills: List[str] = Field(default_factory=list)
    enable_browser: bool = True
    enable_sandbox: bool = True
    enable_firecrawl: bool = True
    context: Dict[str, Any] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    chat_id: str
    response: str
    steps: List[Dict[str, Any]] = Field(default_factory=list)


class ParallelChatRequest(BaseModel):
    message: str
    model: str = Field(default="openai/gpt-4o")
    system_prompt: Optional[str] = None
    max_subtasks: int = Field(default=4, ge=1, le=8)
    stream_thinking: bool = True
    context: Dict[str, Any] = Field(default_factory=dict)


class ThinkingStreamRequest(BaseModel):
    chat_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    message: str
    model: str = Field(default="openai/gpt-4o")
    system_prompt: Optional[str] = None
    skills: List[str] = Field(default_factory=list)
    enable_browser: bool = True
    enable_sandbox: bool = True
    enable_firecrawl: bool = True


class SandboxCommand(BaseModel):
    chat_id: str
    command: str
    timeout: int = 60


class BrowserAction(BaseModel):
    chat_id: str
    action: str  # navigate, click, type, screenshot, scroll, etc.
    params: Dict[str, Any] = Field(default_factory=dict)


class FirecrawlRequest(BaseModel):
    url: str
    formats: List[str] = Field(default_factory=lambda: ["markdown"])


class SkillInstall(BaseModel):
    name: str
    code: str


# ---- Health ----

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "astra",
        "version": "2.0.0",
        "features": ["agent", "parallel_agents", "thinking_stream", "sandbox", "browser", "firecrawl", "skills"]
    }


# ---- Chat / Agent ----

@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, background_tasks: BackgroundTasks):
    if not agent_runner:
        raise HTTPException(status_code=503, detail="Agent not initialized")
    try:
        result = await agent_runner.run(
            chat_id=req.chat_id,
            message=req.message,
            model=req.model,
            system_prompt=req.system_prompt,
            skills=req.skills,
            enable_browser=req.enable_browser,
            enable_sandbox=req.enable_sandbox,
            enable_firecrawl=req.enable_firecrawl,
            context=req.context,
        )
        # Schedule sandbox cleanup after timeout
        if req.enable_sandbox:
            background_tasks.add_task(
                _delayed_sandbox_cleanup, req.chat_id, SANDBOX_TIMEOUT
            )
        return ChatResponse(
            chat_id=req.chat_id,
            response=result.get("response", ""),
            steps=result.get("steps", []),
        )
    except Exception as e:
        logger.exception("Agent run failed")
        raise HTTPException(status_code=500, detail=str(e))


async def _delayed_sandbox_cleanup(chat_id: str, delay: int):
    await asyncio.sleep(delay)
    if sandbox_mgr:
        await sandbox_mgr.destroy(chat_id)
        logger.info(f"Sandbox {chat_id} cleaned up after {delay}s")


# ---- Parallel Agents ----

@app.post("/chat/parallel")
async def parallel_chat(req: ParallelChatRequest):
    """Run multiple agents in parallel and return structured results."""
    if not parallel_orchestrator:
        raise HTTPException(status_code=503, detail="Parallel orchestrator not initialized")
    
    try:
        results = []
        async for update in parallel_orchestrator.run_parallel(
            query=req.message,
            model=req.model,
            system_prompt=req.system_prompt,
            max_subtasks=req.max_subtasks,
            stream_thinking=req.stream_thinking,
        ):
            results.append(update)
        
        # Return final result
        final = results[-1] if results else {"type": "final", "data": {"response": "No result"}}
        return final["data"]
    except Exception as e:
        logger.exception("Parallel agent run failed")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/chat/parallel/stream")
async def parallel_chat_stream(req: ParallelChatRequest):
    """Stream parallel agent execution in real-time."""
    if not parallel_orchestrator:
        raise HTTPException(status_code=503, detail="Parallel orchestrator not initialized")
    
    async def event_generator():
        async for update in parallel_orchestrator.run_parallel(
            query=req.message,
            model=req.model,
            system_prompt=req.system_prompt,
            max_subtasks=req.max_subtasks,
            stream_thinking=req.stream_thinking,
        ):
            yield f"data: {json.dumps(update)}\n\n"
        yield "data: [DONE]\n\n"
    
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
    )


@app.get("/chat/parallel/{job_id}")
async def get_parallel_job_status(job_id: str):
    """Get status of a running or completed parallel job."""
    if not parallel_orchestrator:
        raise HTTPException(status_code=503, detail="Parallel orchestrator not initialized")
    
    status = await parallel_orchestrator.get_job_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail="Job not found")
    
    return status


# ---- Thinking Stream ----

@app.post("/chat/thinking-stream")
async def thinking_stream(req: ThinkingStreamRequest):
    """
    Stream the agent's thinking process in real-time.
    Shows reasoning, tool calls, and intermediate steps as they happen.
    """
    if not agent_runner:
        raise HTTPException(status_code=503, detail="Agent not initialized")
    
    async def event_generator():
        created = int(time.time())
        chat_id = req.chat_id
        
        # Send initial event
        yield f'data: {json.dumps({"type": "start", "chat_id": chat_id, "timestamp": created})}\n\n'
        
        try:
            async for chunk in agent_runner.run_stream(
                chat_id=chat_id,
                message=req.message,
                model=req.model,
                system_prompt=req.system_prompt,
                skills=req.skills,
                enable_browser=req.enable_browser,
                enable_sandbox=req.enable_sandbox,
                enable_firecrawl=req.enable_firecrawl,
                context={},
                history=[],
            ):
                # Parse chunk type for structured events
                if '<details type="reasoning">' in chunk:
                    event_type = "reasoning_start"
                elif '</details>' in chunk and 'reasoning' in chunk:
                    event_type = "reasoning_end"
                elif '<details type="tool_calls">' in chunk:
                    event_type = "tool_call"
                else:
                    event_type = "content"
                
                event = {
                    "type": event_type,
                    "chat_id": chat_id,
                    "timestamp": int(time.time()),
                    "content": chunk,
                }
                yield f'data: {json.dumps(event)}\n\n'
        except Exception as e:
            logger.exception("Thinking stream failed")
            yield f'data: {json.dumps({"type": "error", "chat_id": chat_id, "error": str(e)})}\n\n'
        
        yield f'data: {json.dumps({"type": "complete", "chat_id": chat_id, "timestamp": int(time.time())})}\n\n'
        yield "data: [DONE]\n\n"
    
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
    )


# ---- Sandbox ----

@app.post("/sandbox/exec")
async def sandbox_exec(req: SandboxCommand):
    if not sandbox_mgr:
        raise HTTPException(status_code=503, detail="Sandbox manager not ready")
    try:
        output = await sandbox_mgr.exec(req.chat_id, req.command, req.timeout)
        return {"chat_id": req.chat_id, "output": output}
    except Exception as e:
        logger.exception("Sandbox exec failed")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/sandbox/destroy/{chat_id}")
async def sandbox_destroy(chat_id: str):
    if not sandbox_mgr:
        raise HTTPException(status_code=503, detail="Sandbox manager not ready")
    await sandbox_mgr.destroy(chat_id)
    return {"chat_id": chat_id, "status": "destroyed"}


# ---- Browser ----

@app.post("/browser/action")
async def browser_action(req: BrowserAction):
    if not browser_mgr:
        raise HTTPException(status_code=503, detail="Browser manager not ready")
    try:
        result = await browser_mgr.action(req.chat_id, req.action, req.params)
        return {"chat_id": req.chat_id, "result": result}
    except Exception as e:
        logger.exception("Browser action failed")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/browser/close/{chat_id}")
async def browser_close(chat_id: str):
    if not browser_mgr:
        raise HTTPException(status_code=503, detail="Browser manager not ready")
    await browser_mgr.close(chat_id)
    return {"chat_id": chat_id, "status": "closed"}


# ---- Firecrawl ----

@app.post("/firecrawl/scrape")
async def firecrawl_scrape(req: FirecrawlRequest):
    if not firecrawl_client:
        raise HTTPException(status_code=503, detail="Firecrawl not ready")
    try:
        data = await firecrawl_client.scrape(req.url, formats=req.formats)
        return {"url": req.url, "data": data}
    except Exception as e:
        logger.exception("Firecrawl scrape failed")
        raise HTTPException(status_code=500, detail=str(e))


# ---- Skills ----

@app.get("/skills")
async def list_skills():
    if not skills_mgr:
        raise HTTPException(status_code=503, detail="Skills manager not ready")
    return skills_mgr.list_skills()


@app.post("/skills/install")
async def install_skill(req: SkillInstall):
    if not skills_mgr:
        raise HTTPException(status_code=503, detail="Skills manager not ready")
    skills_mgr.install_skill(req.name, req.code)
    return {"name": req.name, "status": "installed"}


@app.get("/skills/{name}")
async def get_skill(name: str):
    if not skills_mgr:
        raise HTTPException(status_code=503, detail="Skills manager not ready")
    skill = skills_mgr.get_skill(name)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    return skill


# ---- Models (OpenRouter) ----

@app.get("/models")
async def list_models():
    if not openrouter_client:
        raise HTTPException(status_code=503, detail="OpenRouter not ready")
    try:
        models = await openrouter_client.list_models()
        return {"models": models}
    except Exception as e:
        logger.exception("Failed to list models")
        raise HTTPException(status_code=500, detail=str(e))


# ---- OpenAI Compatible API ----

class OpenAIChatRequest(BaseModel):
    model: str
    messages: List[Dict[str, Any]]
    stream: bool = False
    temperature: Optional[float] = 0.7
    max_tokens: Optional[int] = None
    # OpenWebUI sends extra fields; ignore them
    class Config:
        extra = "allow"


class OpenAIModelsResponse(BaseModel):
    object: str = "list"
    data: List[Dict[str, Any]]


@app.get("/v1/models", response_model=OpenAIModelsResponse)
async def openai_list_models():
    if not openrouter_client:
        raise HTTPException(status_code=503, detail="OpenRouter not ready")
    try:
        models = await openrouter_client.list_models()
        data = []
        for m in models:
            model_id = m.get("id", "")
            data.append({
                "id": f"astra/{model_id}",
                "object": "model",
                "created": int(time.time()),
                "owned_by": "astra",
                "name": m.get("name", model_id),
            })
        return {"object": "list", "data": data}
    except Exception as e:
        logger.exception("Failed to list models")
        raise HTTPException(status_code=500, detail=str(e))


def _build_openai_chat_params(req: OpenAIChatRequest):
    """Extract model, last user message, history and skills from an OpenAI-format request."""
    model = req.model
    if model.startswith("astra/"):
        model = model[6:]

    messages = req.messages or []
    last_user_msg = ""
    history = []
    if messages:
        last_user_idx = None
        for i in reversed(range(len(messages))):
            if messages[i].get("role") == "user":
                last_user_idx = i
                break
        if last_user_idx is not None:
            last_user_msg = str(messages[last_user_idx].get("content", ""))
            history = messages[:last_user_idx]
        else:
            last_user_msg = str(messages[-1].get("content", ""))
            history = messages[:-1]

    chat_id = str(uuid.uuid4())
    available_skills = []
    if skills_mgr:
        available_skills = [s["name"] for s in skills_mgr.list_skills()]

    return model, last_user_msg, history, chat_id, available_skills


async def _stream_agent_response(chat_id, last_user_msg, model, history, skills):
    """Async generator that yields SSE lines for the agent stream."""
    created = int(time.time())
    # First chunk: role
    yield f'data: {{"id":"chatcmpl-{chat_id}","object":"chat.completion.chunk","created":{created},"model":"astra/{model}","choices":[{{"index":0,"delta":{{"role":"assistant"}},"finish_reason":null}}]}}\n\n'

    try:
        async for chunk in agent_runner.run_stream(
            chat_id=chat_id,
            message=last_user_msg,
            model=model,
            system_prompt=None,
            skills=skills,
            enable_browser=True,
            enable_sandbox=True,
            enable_firecrawl=True,
            context={},
            history=history,
        ):
            # Escape JSON string
            safe = chunk.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            yield f'data: {{"id":"chatcmpl-{chat_id}","object":"chat.completion.chunk","created":{created},"model":"astra/{model}","choices":[{{"index":0,"delta":{{"content":"{safe}"}},"finish_reason":null}}]}}\n\n'
    except Exception as e:
        logger.exception("Agent stream failed")
        safe_err = str(e).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        yield f'data: {{"id":"chatcmpl-{chat_id}","object":"chat.completion.chunk","created":{created},"model":"astra/{model}","choices":[{{"index":0,"delta":{{"content":"{safe_err}"}},"finish_reason":null}}]}}\n\n'

    yield f'data: {{"id":"chatcmpl-{chat_id}","object":"chat.completion.chunk","created":{created},"model":"astra/{model}","choices":[{{"index":0,"delta":{{}},"finish_reason":"stop"}}]}}\n\n'
    yield "data: [DONE]\n\n"


@app.post("/v1/chat/completions")
async def openai_chat(req: OpenAIChatRequest):
    if not agent_runner:
        raise HTTPException(status_code=503, detail="Agent not initialized")

    model, last_user_msg, history, chat_id, available_skills = _build_openai_chat_params(req)

    if req.stream:
        return StreamingResponse(
            _stream_agent_response(chat_id, last_user_msg, model, history, available_skills),
            media_type="text/event-stream",
        )

    try:
        result = await agent_runner.run(
            chat_id=chat_id,
            message=last_user_msg,
            model=model,
            system_prompt=None,
            skills=available_skills,
            enable_browser=True,
            enable_sandbox=True,
            enable_firecrawl=True,
            context={},
            history=history,
        )
        answer = result.get("response", "")
        return {
            "id": f"chatcmpl-{chat_id}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": req.model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": answer},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }
    except Exception as e:
        logger.exception("OpenAI chat completion failed")
        raise HTTPException(status_code=500, detail=str(e))


# ---- Background cleanup task ----

@app.on_event("startup")
async def startup_cleanup_task():
    """Periodically clean up old parallel jobs."""
    async def cleanup_loop():
        while True:
            await asyncio.sleep(3600)  # Every hour
            if parallel_orchestrator:
                parallel_orchestrator.cleanup_old_jobs()
    
    # Start cleanup in background
    asyncio.create_task(cleanup_loop())


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8081, reload=True)
