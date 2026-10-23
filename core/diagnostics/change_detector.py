import os
import subprocess
from typing import Dict, Any, List, Set, Optional


class ChangeDetector:
    """
    Inspects git status/diff, modified files, environment changes,
    and maps them to potentially affected features via a dependency map.
    """

    DEPENDENCY_MAP = {
        "core/research/": ["current_information", "web_search", "source_verification", "research_agent"],
        "core/routing/": ["model_router", "model_fallback", "chat", "current_information"],
        "core/providers/": ["gemini", "groq", "openrouter", "ollama", "tavily", "maps", "model_router", "model_fallback"],
        "core/memory/": ["memory", "chat", "current_information"],
        "core/actions/": ["phone_actions"],
        "core/ocr_service.py": ["ocr"],
        "server/": ["backend_server", "database"],
        "ai/": ["chat", "current_information", "model_router"],
        ".env": ["gemini", "groq", "openrouter", "ollama", "tavily", "maps"]
    }

    @classmethod
    def get_changed_files(cls, project_root: Optional[str] = None) -> List[str]:
        """Gets changed or untracked files via Git when available."""
        root = project_root or os.path.abspath(os.path.join(os.path.dirname(__file__), "../../"))
        changed = []
        try:
            # Check git status
            res = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=5
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    parts = line.strip().split(maxsplit=1)
                    if len(parts) == 2:
                        changed.append(parts[1].replace('\\', '/'))
        except Exception:
            pass
        return changed

    @classmethod
    def map_changed_files_to_features(cls, changed_files: List[str]) -> Dict[str, Any]:
        """
        Maps changed files to potentially affected features.
        Uses non-conclusive language ('Potentially affected features').
        """
        affected_features: Set[str] = set()
        
        for f in changed_files:
            norm_f = f.replace('\\', '/')
            for prefix, feats in cls.DEPENDENCY_MAP.items():
                if norm_f.startswith(prefix) or prefix in norm_f:
                    affected_features.update(feats)

        return {
            "changed_files": changed_files,
            "changed_files_count": len(changed_files),
            "potentially_affected_features": sorted(list(affected_features))
        }

    @classmethod
    def get_smart_test_selection(cls, changed_files: List[str]) -> List[str]:
        """Returns list of feature test IDs that need to run based on changed files."""
        if not changed_files:
            # If no git changes detected or not git, return all critical features
            return ["gemini", "tavily", "chat", "current_information", "source_verification", "model_router", "model_fallback", "backend_server", "database"]
        
        mapping = cls.map_changed_files_to_features(changed_files)
        affected = mapping.get("potentially_affected_features", [])
        if not affected:
            return ["chat", "current_information", "model_router", "backend_server"]
        return affected


change_detector = ChangeDetector()
