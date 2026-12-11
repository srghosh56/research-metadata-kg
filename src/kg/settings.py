"""Configuration: config.yaml for structure, environment for secrets and URLs."""

from __future__ import annotations

import functools
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class EnvSettings(BaseSettings):
    """Secrets and connection URLs, from the environment / .env only."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    contact_email: str = "nobody@example.org"
    github_token: str = ""
    database_url: str = ""
    oxigraph_url: str = ""
    api_key_hashes: str = ""
    neo4j_password: str = "localdevpassword"

    @field_validator(
        "llm_base_url", "llm_model", "contact_email", "database_url", "oxigraph_url", mode="before"
    )
    @classmethod
    def _first_token(cls, value: object) -> object:
        """Tolerate inline notes after a value (e.g. `model   (or other-model)`)."""
        if isinstance(value, str):
            parts = value.strip().split()
            return parts[0] if parts else ""
        return value


class SliceConfig(BaseModel):
    max_records_per_source: int = 15000


class Config(BaseModel):
    """Parsed config.yaml. Unknown sections are kept in `raw` for module-local use."""

    project: dict[str, Any] = Field(default_factory=dict)
    slice: dict[str, SliceConfig] = Field(default_factory=dict)
    sources: dict[str, dict[str, Any]] = Field(default_factory=dict)
    authorities: dict[str, dict[str, Any]] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)

    def section(self, name: str) -> dict[str, Any]:
        value = self.raw.get(name, {})
        return value if isinstance(value, dict) else {}

    @property
    def namespace(self) -> str:
        return str(self.project.get("namespace", "https://w3id.org/rmkg/"))

    def user_agent(self, env: EnvSettings) -> str:
        template = str(self.project.get("user_agent", "research-metadata-kg/0.1 (mailto:{contact_email})"))
        return template.format(contact_email=env.contact_email)

    def slice_config(self, name: str) -> SliceConfig:
        return self.slice.get(name, SliceConfig())


@functools.lru_cache(maxsize=4)
def load_config(path: str | None = None) -> Config:
    config_path = Path(path or os.environ.get("KG_CONFIG") or PROJECT_ROOT / "config.yaml")
    data: dict[str, Any] = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    known = {k: data[k] for k in ("project", "slice", "sources", "authorities") if k in data}
    return Config(**known, raw=data)


@functools.lru_cache(maxsize=1)
def load_env() -> EnvSettings:
    return EnvSettings()


def data_dir(*parts: str) -> Path:
    base = Path(os.environ.get("KG_DATA_DIR", PROJECT_ROOT / "data"))
    path = base.joinpath(*parts)
    path.mkdir(parents=True, exist_ok=True)
    return path
