from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


SOURCE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(SOURCE_DIR / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-flash-latest").strip()
    database_path: Path = Path(
        os.getenv(
            "FRIDGECHEF_DB",
            str(SOURCE_DIR / "data" / "fridgechef.db"),
        )
    )
    max_agent_steps: int = int(os.getenv("MAX_AGENT_STEPS", "10"))
    max_replans: int = int(os.getenv("MAX_REPLANS", "2"))
    llm_enabled: bool = os.getenv("LLM_ENABLED", "1") not in {"0", "false", "False"}


settings = Settings()
