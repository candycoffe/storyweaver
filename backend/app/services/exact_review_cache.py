"""Short-lived, bounded reuse of successful explicit review operations only.

Keys never contain raw prose; a hit means the exact task and effective inputs
match. Results are copied before reuse; no fake provider/usage log is emitted.
"""
from __future__ import annotations
import hashlib
import json
import time
from collections import OrderedDict
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from threading import Lock

MAX_ENTRIES = 64
TTL_SECONDS = 180
_values = OrderedDict()
_lock = Lock()


def fingerprint(*values) -> str:
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def config_identity(settings, endpoint: str) -> tuple:
    # Include settings object identity: refresh/reconfiguration invalidates
    # reuse without ever inspecting credentials.
    from app.llm.model_policy import select_model
    base_url = settings.minimax_base_url if settings.llm_provider.strip().lower() == "minimax" else settings.deepseek_base_url
    return (id(settings), settings.llm_provider, base_url,
            select_model(endpoint, settings.llm_model, settings.llm_task_models),
            settings.max_output_tokens, settings.continuation_strategy,
            tuple(sorted(settings.content_model_windows.items())))


def node_scope(path) -> list[tuple]:
    return [(node.id, node.parent_id, node.title, node.summary, node.content_generation, fingerprint(node.content))
            for node in path]


def row_scope(rows) -> list[dict]:
    result = []
    for row in rows:
        if is_dataclass(row):
            result.append(asdict(row))
        else:
            data = {column.key: getattr(row, column.key) for column in row.__table__.columns}
            # Replayed versions can have unchanged payloads but different provenance.
            data.update((key, value) for key, value in vars(row).items()
                        if key.startswith("_resolved_"))
            result.append(data)
    return result


def get(key: str):
    with _lock:
        entry = _values.get(key)
        if entry is None:
            return None
        expiration, value = entry
        if expiration <= time.monotonic():
            del _values[key]
            return None
        _values.move_to_end(key)
        return deepcopy(value)


def put(key: str, value) -> None:
    with _lock:
        _values[key] = (time.monotonic() + TTL_SECONDS, deepcopy(value))
        _values.move_to_end(key)
        while len(_values) > MAX_ENTRIES:
            _values.popitem(last=False)
