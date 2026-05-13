"""
Astra Multi-Agent Parallel Orchestrator
Coordinates multiple agents working simultaneously on sub-tasks.
"""
import json
import asyncio
import uuid
from typing import Dict, Any, List, Optional, AsyncGenerator
from dataclasses import dataclass, field
from loguru import logger

from agent import AgentRunner


@dataclass
class AgentTask:
    task_id: str
    agent_name: str
    description: str
    model: str = "openai/gpt-4o"
    system_prompt: Optional[str] = None
    skills: List[str] = field(default_factory=list)
    enable_browser: bool = True
    enable_sandbox: bool = True
    enable_firecrawl: bool = True
    context: Dict[str, Any] = field(default_factory=dict)
    history: List[Dict[str, Any]] = field(default_factory=list)
    result: Optional[str] = None
    error: Optional[str] = None
    status: str = "pending"  # pending, running, completed, failed
    steps: List[Dict[str, Any]] = field(default_factory=list)
    thinking_log: List[str] = field(default_factory=list)


@dataclass
class ParallelJob:
    job_id: str
    original_query: str
    tasks: List[AgentTask] = field(default_factory=list)
    final_result: Optional[str] = None
    status: str = "pending"  # pending, running, completed, failed
    created_at: float = field(default_factory=lambda: asyncio.get_event_loop().time())
    completed_at: Optional[float] = None


class ParallelAgentOrchestrator:
    """
    Orchestrates multiple agents to work in parallel on decomposed tasks.
    
    Flow:
    1. Analyze query and decompose into sub-tasks
    2. Spawn parallel agent workers
    3. Stream thinking from each agent in real-time
    4. Synthesize results into coherent final answer
    """
    
    def __init__(self, agent_runner: AgentRunner):
        self.agent_runner = agent_runner
        self.active_jobs: Dict[str, ParallelJob] = {}
        self._lock = asyncio.Lock()
    
    async def decompose_task(
        self,
        query: str,
        model: str = "openai/gpt-4o",
        max_subtasks: int = 4
    ) -> List[AgentTask]:
        """
        Use LLM to decompose a complex query into parallel sub-tasks.
        Returns list of AgentTask objects ready to execute.
        """
        decomposition_prompt = f"""You are a task decomposition specialist. Break the following user query into {max_subtasks} or fewer parallel sub-tasks.

**User Query:** {query}

**Rules:**
1. Each sub-task should be independent and parallelizable
2. Sub-tasks should cover different aspects of the query
3. Be specific about what each agent should do
4. If the query is simple, return a single sub-task

**Output Format:** Return ONLY a JSON array of objects:
```json
[
  {{
    "agent_name": "researcher|coder|analyst|browser|general",
    "description": "detailed task description",
    "model": "{model}",
    "skills": [],
    "enable_browser": true,
    "enable_sandbox": true,
    "enable_firecrawl": true
  }}
]
```

Return ONLY the JSON array, no other text."""

        messages = [
            {"role": "system", "content": "You are a task decomposition engine. Output valid JSON only."},
            {"role": "user", "content": decomposition_prompt}
        ]
        
        try:
            resp = await self.agent_runner.llm.chat_completion(
                messages=messages,
                model=model,
                temperature=0.3,
            )
            content = resp["choices"][0]["message"].get("content", "[]")
            
            # Extract JSON from markdown code blocks if present
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0].strip()
            elif "```" in content:
                content = content.split("```")[1].split("```")[0].strip()
            
            subtasks_data = json.loads(content)
            tasks = []
            for i, st in enumerate(subtasks_data):
                task = AgentTask(
                    task_id=f"task_{i}_{uuid.uuid4().hex[:8]}",
                    agent_name=st.get("agent_name", f"agent_{i}"),
                    description=st.get("description", "Process query"),
                    model=st.get("model", model),
                    skills=st.get("skills", []),
                    enable_browser=st.get("enable_browser", True),
                    enable_sandbox=st.get("enable_sandbox", True),
                    enable_firecrawl=st.get("enable_firecrawl", True),
                )
                tasks.append(task)
            
            if not tasks:
                # Fallback: single task
                tasks.append(AgentTask(
                    task_id=f"task_0_{uuid.uuid4().hex[:8]}",
                    agent_name="general",
                    description=query,
                    model=model,
                ))
            
            return tasks
        except Exception as e:
            logger.error(f"Task decomposition failed: {e}")
            # Fallback: single task
            return [AgentTask(
                task_id=f"task_0_{uuid.uuid4().hex[:8]}",
                agent_name="general",
                description=query,
                model=model,
            )]
    
    async def run_parallel(
        self,
        query: str,
        model: str = "openai/gpt-4o",
        system_prompt: Optional[str] = None,
        max_subtasks: int = 4,
        stream_thinking: bool = True,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Run multiple agents in parallel and yield real-time updates.
        
        Yields dicts with keys:
        - type: "decomposition" | "agent_start" | "agent_thinking" | "agent_step" | "agent_complete" | "synthesis" | "final"
        - job_id: str
        - task_id: str (for agent_* events)
        - agent_name: str
        - data: Any
        """
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        
        # Step 1: Decompose
        yield {
            "type": "status",
            "job_id": job_id,
            "data": {"message": "Decomposing task into parallel sub-tasks...", "status": "decomposing"}
        }
        
        tasks = await self.decompose_task(query, model, max_subtasks)
        
        job = ParallelJob(
            job_id=job_id,
            original_query=query,
            tasks=tasks,
            status="running"
        )
        
        async with self._lock:
            self.active_jobs[job_id] = job
        
        yield {
            "type": "decomposition",
            "job_id": job_id,
            "data": {
                "task_count": len(tasks),
                "tasks": [
                    {"task_id": t.task_id, "agent_name": t.agent_name, "description": t.description}
                    for t in tasks
                ]
            }
        }
        
        # Step 2: Run agents in parallel
        yield {
            "type": "status",
            "job_id": job_id,
            "data": {"message": f"Running {len(tasks)} agents in parallel...", "status": "running"}
        }
        
        # Create worker tasks
        worker_coros = [
            self._run_agent_worker(job, task, stream_thinking)
            for task in tasks
        ]
        
        # Collect results as they complete
        results = await asyncio.gather(*worker_coros, return_exceptions=True)
        
        # Step 3: Synthesize results
        yield {
            "type": "status",
            "job_id": job_id,
            "data": {"message": "Synthesizing results...", "status": "synthesizing"}
        }
        
        final_answer = await self._synthesize_results(job, query, model)
        job.final_result = final_answer
        job.status = "completed"
        job.completed_at = asyncio.get_event_loop().time()
        
        yield {
            "type": "final",
            "job_id": job_id,
            "data": {
                "response": final_answer,
                "tasks": [
                    {
                        "task_id": t.task_id,
                        "agent_name": t.agent_name,
                        "status": t.status,
                        "result": t.result,
                        "error": t.error,
                    }
                    for t in tasks
                ],
                "duration": job.completed_at - job.created_at if job.completed_at else None,
            }
        }
    
    async def _run_agent_worker(
        self,
        job: ParallelJob,
        task: AgentTask,
        stream_thinking: bool = True
    ) -> None:
        """Run a single agent worker and update task status."""
        task.status = "running"
        
        if stream_thinking:
            # Use streaming mode to capture thinking in real-time
            thinking_buffer = []
            steps_buffer = []
            
            try:
                async for chunk in self.agent_runner.run_stream(
                    chat_id=f"{job.job_id}_{task.task_id}",
                    message=task.description,
                    model=task.model,
                    system_prompt=task.system_prompt,
                    skills=task.skills,
                    enable_browser=task.enable_browser,
                    enable_sandbox=task.enable_sandbox,
                    enable_firecrawl=task.enable_firecrawl,
                    context=task.context,
                    history=task.history,
                ):
                    thinking_buffer.append(chunk)
                    # Update thinking log (keep last 50 entries to avoid memory issues)
                    task.thinking_log = thinking_buffer[-50:]
                    
                    # Extract steps from details blocks
                    if '<details type="tool_calls">' in chunk:
                        steps_buffer.append({"type": "tool_call", "content": chunk})
                        task.steps = steps_buffer[-20:]
            except Exception as e:
                logger.error(f"Agent worker {task.agent_name} failed: {e}")
                task.error = str(e)
                task.status = "failed"
                return
            
            # Combine all chunks into final result
            full_response = "".join(thinking_buffer)
            # Extract final answer (after last </details>)
            if "</details>" in full_response:
                parts = full_response.split("</details>")
                final_answer = parts[-1].strip()
            else:
                final_answer = full_response.strip()
            
            task.result = final_answer
            task.status = "completed" if not task.error else "failed"
        else:
            # Use non-streaming mode
            try:
                result = await self.agent_runner.run(
                    chat_id=f"{job.job_id}_{task.task_id}",
                    message=task.description,
                    model=task.model,
                    system_prompt=task.system_prompt,
                    skills=task.skills,
                    enable_browser=task.enable_browser,
                    enable_sandbox=task.enable_sandbox,
                    enable_firecrawl=task.enable_firecrawl,
                    context=task.context,
                    history=task.history,
                )
                task.result = result.get("response", "")
                task.steps = result.get("steps", [])
                task.status = "completed"
            except Exception as e:
                logger.error(f"Agent worker {task.agent_name} failed: {e}")
                task.error = str(e)
                task.status = "failed"
    
    async def _synthesize_results(
        self,
        job: ParallelJob,
        original_query: str,
        model: str
    ) -> str:
        """Synthesize parallel agent results into a coherent answer."""
        
        # Build synthesis prompt
        results_text = []
        for task in job.tasks:
            if task.error:
                results_text.append(f"### {task.agent_name} (FAILED)\nError: {task.error}")
            else:
                results_text.append(f"### {task.agent_name}\n{task.result}")
        
        synthesis_prompt = f"""You are a synthesis specialist. Combine the results from multiple parallel agents into a single coherent answer.

**Original Query:** {original_query}

**Agent Results:**

{"\n\n".join(results_text)}

**Instructions:**
1. Synthesize all agent results into a unified, coherent response
2. Resolve any conflicts between different agent findings
3. Present the information in a clear, structured format
4. If agents failed, work with the available results
5. Always directly answer the original query

Provide a comprehensive final answer:"""

        messages = [
            {"role": "system", "content": "You are a result synthesis specialist. Create coherent, comprehensive answers from multiple sources."},
            {"role": "user", "content": synthesis_prompt}
        ]
        
        try:
            resp = await self.agent_runner.llm.chat_completion(
                messages=messages,
                model=model,
                temperature=0.7,
            )
            return resp["choices"][0]["message"].get("content", "Synthesis failed")
        except Exception as e:
            logger.error(f"Synthesis failed: {e}")
            # Fallback: concatenate results
            return f"## Combined Results\n\n" + "\n\n".join(results_text)
    
    async def get_job_status(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Get current status of a parallel job."""
        job = self.active_jobs.get(job_id)
        if not job:
            return None
        
        return {
            "job_id": job.job_id,
            "status": job.status,
            "query": job.original_query,
            "task_count": len(job.tasks),
            "completed_tasks": sum(1 for t in job.tasks if t.status in ("completed", "failed")),
            "tasks": [
                {
                    "task_id": t.task_id,
                    "agent_name": t.agent_name,
                    "status": t.status,
                    "result_preview": (t.result[:200] + "...") if t.result and len(t.result) > 200 else t.result,
                    "error": t.error,
                }
                for t in job.tasks
            ],
            "final_result": job.final_result,
            "duration": job.completed_at - job.created_at if job.completed_at else None,
        }
    
    def cleanup_old_jobs(self, max_age_seconds: float = 3600):
        """Remove completed jobs older than max_age_seconds."""
        now = asyncio.get_event_loop().time()
        to_remove = [
            job_id for job_id, job in self.active_jobs.items()
            if job.status == "completed" and job.completed_at and (now - job.completed_at) > max_age_seconds
        ]
        for job_id in to_remove:
            del self.active_jobs[job_id]
        if to_remove:
            logger.info(f"Cleaned up {len(to_remove)} old parallel jobs")
