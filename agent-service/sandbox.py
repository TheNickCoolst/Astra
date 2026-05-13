"""
Docker Sandbox Manager
Spawns ephemeral Ubuntu containers per chat.
"""
import asyncio
import docker
from docker.errors import NotFound
from typing import Dict, Optional
from loguru import logger
import os


class SandboxManager:
    def __init__(
        self,
        image: str = "ubuntu:22.04",
        network: str = None,
    ):
        self.client = docker.from_env()
        self.image = image
        self.network = network or os.getenv("SANDBOX_NETWORK", "agent-network")
        self._containers: Dict[str, str] = {}  # chat_id -> container_id
        self._lock = asyncio.Lock()

    async def _ensure_image(self):
        try:
            self.client.images.get(self.image)
        except NotFound:
            logger.info(f"Pulling sandbox image {self.image}...")
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, lambda: self.client.images.pull(self.image))

    def _remove_container_by_name(self, name: str):
        try:
            c = self.client.containers.get(name)
            c.stop(timeout=2)
            c.remove(force=True)
            logger.info(f"Removed stale container {name}")
        except NotFound:
            pass
        except Exception as e:
            logger.warning(f"Could not remove stale container {name}: {e}")

    async def get_or_create(self, chat_id: str) -> str:
        async with self._lock:
            if chat_id in self._containers:
                container_id = self._containers[chat_id]
                try:
                    container = self.client.containers.get(container_id)
                    if container.status == "running":
                        return container_id
                except NotFound:
                    pass
                self._containers.pop(chat_id, None)

            await self._ensure_image()
            name = f"sandbox-{chat_id}"
            self._remove_container_by_name(name)

            logger.info(f"Creating sandbox for chat {chat_id}")
            loop = asyncio.get_event_loop()

            run_kwargs = {
                "image": self.image,
                "command": "sleep infinity",
                "detach": True,
                "name": name,
                "labels": {"chat_id": chat_id, "managed_by": "agent-service"},
                "mem_limit": "512m",
                "cpu_quota": 100000,
                "auto_remove": False,
            }

            # Only attach network if it exists on the host
            try:
                self.client.networks.get(self.network)
                run_kwargs["network"] = self.network
            except NotFound:
                logger.warning(f"Network {self.network} not found, starting sandbox without custom network")

            try:
                container = await loop.run_in_executor(
                    None,
                    lambda: self.client.containers.run(**run_kwargs),
                )
            except Exception as e:
                # If creation still fails (e.g. name conflict), force-remove and retry once
                if "Conflict" in str(e):
                    logger.warning(f"Conflict creating {name}, force-removing and retrying")
                    self._remove_container_by_name(name)
                    container = await loop.run_in_executor(
                        None,
                        lambda: self.client.containers.run(**run_kwargs),
                    )
                else:
                    raise

            self._containers[chat_id] = container.id
            logger.info(f"Sandbox {chat_id} started: {container.id}")
            return container.id

    async def exec(self, chat_id: str, command: str, timeout: int = 60) -> Dict:
        container_id = await self.get_or_create(chat_id)
        container = self.client.containers.get(container_id)
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            lambda: container.exec_run(
                ["/bin/bash", "-c", command],
                stdout=True,
                stderr=True,
                tty=False,
                workdir="/tmp",
            ),
        )
        stdout = result.output.decode("utf-8", errors="replace") if result.output else ""
        return {
            "exit_code": result.exit_code,
            "stdout": stdout,
            "stderr": "",  # exec_run combines stdout+stderr when demux=False
        }

    async def destroy(self, chat_id: str):
        async with self._lock:
            container_id = self._containers.pop(chat_id, None)
            if not container_id:
                # Also try by name
                name = f"sandbox-{chat_id}"
                self._remove_container_by_name(name)
                return
            try:
                container = self.client.containers.get(container_id)
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(None, container.stop, 5)
                await loop.run_in_executor(None, container.remove, True)
                logger.info(f"Sandbox {chat_id} destroyed")
            except NotFound:
                logger.warning(f"Sandbox {chat_id} already gone")
            except Exception as e:
                logger.error(f"Error destroying sandbox {chat_id}: {e}")

    async def cleanup_all(self):
        logger.info("Cleaning up all sandboxes...")
        tasks = [self.destroy(cid) for cid in list(self._containers.keys())]
        await asyncio.gather(*tasks, return_exceptions=True)

    def list_active(self) -> Dict[str, str]:
        return dict(self._containers)
