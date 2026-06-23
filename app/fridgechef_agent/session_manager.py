from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from .database import Database
from .settings import settings

SOURCE_DIR = Path(__file__).resolve().parents[1]
SESSIONS_DIR = SOURCE_DIR / "data" / "sessions"
TEMPLATE_DB_PATH = SOURCE_DIR / "data" / "template.db"

class SessionManager:
    def __init__(self, sessions_dir: Path = SESSIONS_DIR):
        self.sessions_dir = sessions_dir
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.init_template_db()

    def init_template_db(self) -> None:
        """Initializes the template SQLite database if it does not exist."""
        if not TEMPLATE_DB_PATH.exists():
            TEMPLATE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            print(f"[SessionManager] Initializing template DB at {TEMPLATE_DB_PATH}")
            db = Database(TEMPLATE_DB_PATH)
            index_path = SOURCE_DIR / "data" / "book_index.json"
            if index_path.exists():
                db.seed_recipes_from_index(index_path)
            db.seed_builtin_recipes()

    def validate_session_id(self, session_id: str | None) -> bool:
        """Validates session_id against path traversal and invalid characters."""
        if not session_id or not isinstance(session_id, str):
            return False
        # Only allow alphanumeric, dashes, and underscores
        if not re.match(r"^[a-zA-Z0-9_-]{5,64}$", session_id):
            return False
        # Explicit path traversal checks
        if ".." in session_id or "/" in session_id or "\\" in session_id:
            return False
        return True

    def get_session_path(self, session_id: str) -> Path:
        if not self.validate_session_id(session_id):
            raise ValueError(f"Invalid session ID: {session_id}")
        return self.sessions_dir / session_id

    def get_session_upload_path(self, session_id: str) -> Path:
        path = self.get_session_path(session_id) / "uploads"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def get_session_result_path(self, session_id: str) -> Path:
        path = self.get_session_path(session_id) / "results"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def get_session_db_path(self, session_id: str) -> Path:
        return self.get_session_path(session_id) / "session.db"

    def get_session_db(self, session_id: str) -> Database:
        db_path = self.get_session_db_path(session_id)
        if not db_path.exists():
            # Self-heal or create if validated
            self.create_session(session_id=session_id)
        return Database(db_path)

    def create_session(self, user_id: str = "demo-user", session_id: str | None = None) -> str:
        if session_id:
            if not self.validate_session_id(session_id):
                raise ValueError(f"Invalid session ID: {session_id}")
        else:
            session_id = uuid.uuid4().hex

        session_dir = self.sessions_dir / session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        self.get_session_upload_path(session_id)
        self.get_session_result_path(session_id)

        db_path = self.get_session_db_path(session_id)
        if not db_path.exists():
            # Copy pre-seeded template database
            self.init_template_db()
            shutil.copy(TEMPLATE_DB_PATH, db_path)
            
            # Ensure the user exists in this database
            db = Database(db_path)
            db.execute("INSERT OR IGNORE INTO users(id) VALUES (?)", (user_id,))
            db.execute(
                "INSERT OR IGNORE INTO chat_sessions(id, user_id, title) VALUES (?, ?, ?)",
                (session_id, user_id, "Cuộc trò chuyện mới")
            )

        # Initialize JSON state files if they don't exist
        for filename, default in [
            ("chat_history.json", []),
            ("ingredients.json", []),
            ("recommendations.json", []),
            ("agent_state.json", {}),
            ("plan_history.json", []),
            ("tool_logs.json", [])
        ]:
            file_path = session_dir / filename
            if not file_path.exists():
                file_path.write_text(json.dumps(default, ensure_ascii=False), encoding="utf-8")

        return session_id

    # Chat History JSON helper
    def load_chat_history(self, session_id: str) -> list[dict[str, Any]]:
        path = self.get_session_path(session_id) / "chat_history.json"
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return []
        return []

    def save_chat_history(self, session_id: str, history: list[dict[str, Any]]) -> None:
        path = self.get_session_path(session_id) / "chat_history.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")

    # Agent State JSON helper
    def load_agent_state(self, session_id: str) -> dict[str, Any]:
        path = self.get_session_path(session_id) / "agent_state.json"
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def save_agent_state(self, session_id: str, state: dict[str, Any]) -> None:
        path = self.get_session_path(session_id) / "agent_state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    # Ingredients JSON helper
    def load_ingredients(self, session_id: str) -> list[str]:
        path = self.get_session_path(session_id) / "ingredients.json"
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return []
        return []

    def save_ingredients(self, session_id: str, ingredients: list[str]) -> None:
        path = self.get_session_path(session_id) / "ingredients.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(ingredients, ensure_ascii=False, indent=2), encoding="utf-8")

    # Tool Log helper
    def append_tool_log(self, session_id: str, tool_name: str, input_data: Any, output_data: Any) -> None:
        path = self.get_session_path(session_id) / "tool_logs.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        logs = []
        if path.exists():
            try:
                logs = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                logs = []
        logs.append({
            "tool": tool_name,
            "input": input_data,
            "output": output_data,
            "timestamp": uuid.uuid4().hex[:8]  # simple unique timestamp placeholder
        })
        path.write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_sessions(self, user_id: str) -> list[dict[str, Any]]:
        """Lists sessions by scanning directories and returning metadata."""
        sessions = []
        if not self.sessions_dir.exists():
            return []
        for item in self.sessions_dir.iterdir():
            if item.is_dir() and self.validate_session_id(item.name):
                db_path = item / "session.db"
                if db_path.exists():
                    try:
                        db = Database(db_path)
                        rows = db.query(
                            "SELECT title, created_at, updated_at FROM chat_sessions WHERE user_id=?",
                            (user_id,)
                        )
                        if rows:
                            sessions.append({
                                "id": item.name,
                                "title": rows[0]["title"],
                                "created_at": rows[0]["created_at"],
                                "updated_at": rows[0]["updated_at"]
                            })
                    except Exception as e:
                        # Fallback if DB is locked or corrupted
                        sessions.append({
                            "id": item.name,
                            "title": "Cuộc trò chuyện",
                            "created_at": "",
                            "updated_at": ""
                        })
        sessions.sort(key=lambda x: x.get("updated_at", "") or "", reverse=True)
        return sessions

    def get_orchestrator(self, session_id: str, user_id: str = "demo-user") -> Any:
        if not self.validate_session_id(session_id):
            session_id = self.create_session(user_id)
        
        if not hasattr(self, "_orchestrator_cache"):
            self._orchestrator_cache = {}
        
        if session_id not in self._orchestrator_cache:
            from .bootstrap import build_session_orchestrator
            self._orchestrator_cache[session_id] = build_session_orchestrator(session_id, user_id)
        return self._orchestrator_cache[session_id]

    def find_session_by_cooking_id(self, cooking_session_id: str) -> str | None:
        if not self.sessions_dir.exists():
            return None
        for item in self.sessions_dir.iterdir():
            if item.is_dir() and self.validate_session_id(item.name):
                db_path = item / "session.db"
                if db_path.exists():
                    try:
                        db = Database(db_path)
                        rows = db.query("SELECT id FROM recipe_sessions WHERE id=?", (cooking_session_id,))
                        if rows:
                            return item.name
                    except Exception:
                        pass
        return None

# Global singleton manager
session_manager = SessionManager()
