"""
NEXUS JSON Serialization Normalization Engine
=============================================
Centralized, recursive normalization utility converting complex Python data
structures into standard, JSON-serializable primitives.

Supported Transformations:
- set -> sorted list (deterministic ordering)
- tuple -> list
- Path / PathLike -> str
- Enum -> value
- datetime / date -> isoformat string
- dataclass -> dict
- dict -> {str(k): to_json_safe(v)}
- primitives (str, int, float, bool, None) -> unchanged

Fails fast and clearly with explicit path logging on unsupported types.
"""

import os
import sys
import logging
from enum import Enum
from pathlib import Path
from datetime import datetime, date
from dataclasses import is_dataclass, asdict
from typing import Any, List, Tuple

logger = logging.getLogger("NEXUS.JSONSafe")


def find_non_json_types(value: Any, path: str = "root") -> List[Tuple[str, str, Any]]:
    """
    Recursively inspects a structure and returns a list of tuples:
    [(path, type_name, preview_or_val), ...]
    for any types that cannot be serialized directly by standard json.dumps.
    """
    findings = []
    if value is None or isinstance(value, (str, int, float, bool)):
        return findings
    elif isinstance(value, set):
        try:
            sorted_preview = sorted(list(value), key=lambda x: str(x))
        except Exception:
            sorted_preview = list(value)
        findings.append((path, type(value).__name__, sorted_preview))
    elif isinstance(value, tuple):
        findings.append((path, type(value).__name__, list(value)))
        for idx, item in enumerate(value):
            findings.extend(find_non_json_types(item, f"{path}[{idx}]"))
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            findings.extend(find_non_json_types(item, f"{path}[{idx}]"))
    elif isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                findings.append((f"{path}.key({k})", type(k).__name__, str(k)))
            findings.extend(find_non_json_types(v, f"{path}.{k}"))
    elif isinstance(value, (Path, os.PathLike)):
        findings.append((path, type(value).__name__, str(value)))
    elif isinstance(value, Enum):
        findings.append((path, type(value).__name__, value.value))
    elif isinstance(value, (datetime, date)):
        findings.append((path, type(value).__name__, value.isoformat()))
    elif is_dataclass(value) and not isinstance(value, type):
        findings.append((path, type(value).__name__, "dataclass"))
        findings.extend(find_non_json_types(asdict(value), path))
    else:
        findings.append((path, type(value).__name__, str(value)))

    return findings


def to_json_safe(value: Any, path: str = "root") -> Any:
    """
    Recursively converts arbitrary Python objects into standard JSON-serializable types.
    Strictly avoids calling str() on unknown objects; raises TypeError with exact path.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if isinstance(value, set):
        # Convert set to sorted list for deterministic serialization
        converted = [to_json_safe(v, f"{path}[item]") for v in value]
        try:
            return sorted(converted)
        except TypeError:
            # Fallback sort key if heterogeneous types cannot be directly compared
            return sorted(converted, key=lambda x: str(x))

    if isinstance(value, (list, tuple)):
        return [to_json_safe(v, f"{path}[{idx}]") for idx, v in enumerate(value)]

    if isinstance(value, dict):
        return {
            str(k): to_json_safe(v, f"{path}.{k}")
            for k, v in value.items()
        }

    if isinstance(value, (Path, os.PathLike)):
        return str(value)

    if isinstance(value, Enum):
        return to_json_safe(value.value, path)

    if isinstance(value, (datetime, date)):
        return value.isoformat()

    if is_dataclass(value) and not isinstance(value, type):
        return to_json_safe(asdict(value), path)

    # For unknown/unsupported types, log and fail explicitly
    err_msg = f"Unsupported non-JSON-serializable type at '{path}': {type(value).__name__} ({value!r})"
    logger.error(f"[to_json_safe] {err_msg}")
    raise TypeError(err_msg)


def normalize_source_score(value: Any) -> float:
    """
    Standardizes a source relevance or quality score to the canonical [0.0, 1.0] float range.
    Handles legacy 0-100 values (e.g. 77.0 -> 0.77, 85.0 -> 0.85, 100.0 -> 1.00)
    and securely clamps the output between 0.0 and 1.0.
    """
    try:
        f = float(value)
        if f > 1.0:
            f = f / 100.0
        return round(max(0.0, min(1.0, f)), 2)
    except (ValueError, TypeError):
        return 0.50

