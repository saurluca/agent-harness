"""The model list, read from `models.yaml` at the repo root (the one place model ids live).

Used by the API (`GET /api/models`, per-run choice), the LLM factory and the benchmark.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

MODELS_FILE = Path(__file__).resolve().parent.parent / "models.yaml"
FALLBACK_DEFAULT = "deepseek/deepseek-v4.1-flash"


class ModelSpec(BaseModel):
    id: str
    label: str
    tier: str = ""
    price_in: float | None = None    # USD per 1M input tokens
    price_out: float | None = None   # USD per 1M output tokens


@lru_cache(maxsize=1)
def _load() -> tuple[str, tuple[ModelSpec, ...]]:
    if not MODELS_FILE.exists():
        return FALLBACK_DEFAULT, (ModelSpec(id=FALLBACK_DEFAULT, label=FALLBACK_DEFAULT),)
    raw = yaml.safe_load(MODELS_FILE.read_text(encoding="utf-8")) or {}
    models = tuple(ModelSpec.model_validate(m) for m in raw.get("models") or [])
    default = raw.get("default") or (models[0].id if models else FALLBACK_DEFAULT)
    return default, models


def list_models() -> list[ModelSpec]:
    return list(_load()[1])


def default_model() -> str:
    return os.environ.get("HARNESS_MODEL") or _load()[0]


def resolve_model(model: str | None) -> str:
    """The model id to use for a run. None/empty means the default; an id that is not in
    models.yaml is rejected so every run uses a reviewed model."""
    if not model:
        return default_model()
    ids = {m.id for m in list_models()} | {default_model()}
    if model not in ids:
        raise ValueError(f"unknown model '{model}'; allowed: {', '.join(sorted(ids))}")
    return model
