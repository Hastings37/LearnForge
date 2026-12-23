from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Endpoint:
    base_url: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    thinking: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)


@dataclass(frozen=True)
class Settings:
    home: Path
    chat: Endpoint = field(default_factory=Endpoint)
    coder: Endpoint = field(default_factory=Endpoint)
    vision: Endpoint = field(default_factory=Endpoint)
    embed: Endpoint = field(default_factory=Endpoint)
    document_backend: str = "basic"
    execution: str = "docker"
    runner_image: str = "learnforge-runner:local"
    command_timeout: int = 120
    max_iterations: int = 16
    max_model_calls: int = 24
    max_output_tokens: int = 24000
    feishu_app_id: str = ""
    feishu_app_secret: str = field(default="", repr=False)
    allow_from: tuple[str, ...] = ()
    dense_retrieval: bool = True
    database: Path | None = None

    @property
    def database_path(self) -> Path:
        return self.database or self.home / "learnforge.sqlite3"

    @property
    def use_dense(self) -> bool:
        return self.dense_retrieval and self.embed.configured

    @classmethod
    def load(cls) -> Settings:
        load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)

        def secret(name: str) -> str:
            value = os.getenv(name)
            if not value and (filename := os.getenv(name + "_FILE")):
                return Path(filename).expanduser().read_text(encoding="utf-8").strip()
            return value or ""

        def endpoint(role: str, fallback: Endpoint | None = None) -> Endpoint:
            fallback = fallback or Endpoint()
            prefix = f"LF_{role}_"
            base = os.getenv(prefix + "BASE_URL") or fallback.base_url
            model = os.getenv(prefix + "MODEL") or fallback.model
            key = secret(prefix + "API_KEY")
            if not key and base == fallback.base_url:
                key = fallback.api_key
            thinking = os.getenv(prefix + "THINKING") or (
                fallback.thinking if (base, model) == (fallback.base_url, fallback.model) else ""
            )
            if thinking not in {"", "enabled", "disabled"}:
                raise ValueError(f"{prefix}THINKING must be enabled or disabled")
            return Endpoint(base, model, key or "", thinking)

        chat = endpoint("CHAT")
        dense_retrieval = os.getenv("LF_EMBED_RETRIEVAL", "on").lower()
        database = os.getenv("LF_DB_PATH")
        if dense_retrieval not in {"on", "off"}:
            raise ValueError("LF_EMBED_RETRIEVAL must be on or off")
        return cls(
            home=Path(os.getenv("LF_HOME", ".learnforge")).expanduser().resolve(),
            database=Path(database).expanduser().resolve() if database else None,
            chat=chat,
            coder=endpoint("CODER", chat),
            vision=endpoint("VISION"),
            embed=endpoint("EMBED"),
            dense_retrieval=dense_retrieval == "on",
            document_backend=os.getenv("LF_DOCUMENT_BACKEND", "basic"),
            execution=os.getenv("LF_EXECUTION", "docker"),
            runner_image=os.getenv("LF_RUNNER_IMAGE", "learnforge-runner:local"),
            command_timeout=int(os.getenv("LF_COMMAND_TIMEOUT", "120")),
            max_iterations=int(os.getenv("LF_MAX_ITERATIONS", "16")),
            max_model_calls=int(os.getenv("LF_MAX_MODEL_CALLS", "24")),
            max_output_tokens=int(os.getenv("LF_MAX_OUTPUT_TOKENS", "24000")),
            feishu_app_id=os.getenv("LF_FEISHU_APP_ID", ""),
            feishu_app_secret=secret("LF_FEISHU_APP_SECRET"),
            allow_from=tuple(
                x.strip() for x in os.getenv("LF_FEISHU_ALLOW_FROM", "").split(",") if x.strip()
            ),
        )

    def prepare(self) -> None:
        if self.execution not in {"docker", "local"}:
            raise ValueError("LF_EXECUTION must be docker or local")
        if self.document_backend not in {"basic", "raganything"}:
            raise ValueError("LF_DOCUMENT_BACKEND must be basic or raganything")
        if min(self.command_timeout, self.max_iterations, self.max_model_calls, self.max_output_tokens) < 1:
            raise ValueError("Execution and model budgets must be positive")
        for name in ("blobs", "artifacts", "worktrees", "rag", "media"):
            (self.home / name).mkdir(parents=True, exist_ok=True)
