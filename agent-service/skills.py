"""
Skills manager: loads, installs, and executes user-defined skills.
Skills are Python modules exposing a `run(**kwargs)` function.
"""
import os
import sys
import json
import asyncio
import importlib.util
from typing import Dict, Any, List, Optional
from loguru import logger


class SkillsManager:
    def __init__(self, skills_dir: str = "/app/skills"):
        self.skills_dir = skills_dir
        os.makedirs(skills_dir, exist_ok=True)
        self._cache: Dict[str, Any] = {}

    def list_skills(self) -> List[Dict[str, Any]]:
        skills = []
        for fname in sorted(os.listdir(self.skills_dir)):
            if fname.endswith(".py"):
                name = fname[:-3]
                meta = self._get_meta(name)
                skills.append({"name": name, **meta})
        return skills

    def _get_meta(self, name: str) -> Dict[str, Any]:
        path = os.path.join(self.skills_dir, f"{name}.py")
        meta = {"description": "", "params": []}
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                first = f.readline()
                if first.startswith('"""') or first.startswith("'''"):
                    # very simple doc extraction
                    lines = []
                    for line in f:
                        if line.strip().endswith('"""') or line.strip().endswith("'''"):
                            break
                        lines.append(line.strip())
                    meta["description"] = " ".join(lines)
        return meta

    def install_skill(self, name: str, code: str):
        path = os.path.join(self.skills_dir, f"{name}.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        self._cache.pop(name, None)
        logger.info(f"Skill {name} installed")

    def get_skill(self, name: str) -> Optional[Dict[str, Any]]:
        path = os.path.join(self.skills_dir, f"{name}.py")
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            code = f.read()
        return {"name": name, "code": code, **self._get_meta(name)}

    def load_skill(self, name: str):
        if name in self._cache:
            return self._cache[name]
        path = os.path.join(self.skills_dir, f"{name}.py")
        if not os.path.exists(path):
            raise FileNotFoundError(f"Skill {name} not found")
        spec = importlib.util.spec_from_file_location(f"skill_{name}", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        self._cache[name] = module
        return module

    async def run_skill(self, name: str, **kwargs) -> Any:
        module = self.load_skill(name)
        if hasattr(module, "run"):
            fn = module.run
            if asyncio.iscoroutinefunction(fn):
                return await fn(**kwargs)
            return fn(**kwargs)
        raise RuntimeError(f"Skill {name} has no run() function")
