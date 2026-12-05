"""Load use-case configs (`usecases/*.yaml`) into validated `UseCaseConfig` objects."""
from __future__ import annotations

from pathlib import Path

import yaml

from .contracts import UseCaseConfig

REPO_ROOT = Path(__file__).resolve().parent.parent
USECASE_DIR = REPO_ROOT / "usecases"


def resolve_path(p: str | Path) -> Path:
    """Paths in configs are relative to the repo root."""
    p = Path(p)
    return p if p.is_absolute() else REPO_ROOT / p


def load_usecase(path_or_id: str | Path) -> UseCaseConfig:
    p = Path(path_or_id)
    if p.suffix not in (".yaml", ".yml"):
        p = USECASE_DIR / f"{path_or_id}.yaml"
    p = resolve_path(p) if not p.exists() else p
    if not p.exists():
        raise FileNotFoundError(f"use case not found: {path_or_id}")
    with p.open(encoding="utf-8") as f:
        return UseCaseConfig.model_validate(yaml.safe_load(f))


def list_usecases() -> list[UseCaseConfig]:
    return [load_usecase(p) for p in sorted(USECASE_DIR.glob("*.yaml"))]
