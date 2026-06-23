from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, name TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT 'Cuộc trò chuyện mới',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS conversation_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
    user_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS memory_store (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
    memory_key TEXT NOT NULL, memory_value TEXT NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, memory_key)
);
CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, content TEXT, source TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_recipes_title_source
ON recipes(title, source);
CREATE TABLE IF NOT EXISTS detected_ingredients (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
    user_id TEXT NOT NULL, ingredient TEXT NOT NULL,
    confidence REAL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS refrigerator_inventory (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
    ingredient TEXT NOT NULL, quantity TEXT, expires_at TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS ingredient_inventory (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
    ingredient TEXT NOT NULL COLLATE NOCASE, quantity TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'available', source TEXT DEFAULT 'chat',
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, ingredient)
);
CREATE TABLE IF NOT EXISTS inventory_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    ingredient TEXT NOT NULL COLLATE NOCASE,
    quantity REAL NOT NULL DEFAULT 1,
    unit TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'available',
    source TEXT NOT NULL DEFAULT 'chat',
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(session_id, ingredient)
);
CREATE TABLE IF NOT EXISTS ingredient_usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    session_id TEXT,
    recipe_session_id TEXT NOT NULL,
    ingredient TEXT NOT NULL,
    quantity_used REAL NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    quantity_before REAL NOT NULL,
    quantity_after REAL NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(recipe_session_id, ingredient)
);
CREATE TABLE IF NOT EXISTS user_preferences (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
    preference_key TEXT NOT NULL, preference_value TEXT NOT NULL,
    UNIQUE(user_id, preference_key)
);
CREATE TABLE IF NOT EXISTS cooking_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
    dish_name TEXT NOT NULL, cooked_at TEXT DEFAULT CURRENT_TIMESTAMP,
    rating INTEGER
);
CREATE TABLE IF NOT EXISTS recipe_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
    session_id TEXT, recipe_title TEXT NOT NULL,
    action TEXT NOT NULL DEFAULT 'cooked',
    cooked_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS saved_recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
    recipe_title TEXT NOT NULL, recipe_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, recipe_title)
);
CREATE TABLE IF NOT EXISTS recipe_sessions (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, chat_session_id TEXT,
    recipe_title TEXT NOT NULL, recipe_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    current_step INTEGER NOT NULL DEFAULT 1,
    started_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS recipe_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_session_id TEXT NOT NULL,
    step_number INTEGER NOT NULL,
    instruction TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    completed_at TEXT,
    UNIQUE(recipe_session_id, step_number),
    FOREIGN KEY(recipe_session_id) REFERENCES recipe_sessions(id)
);
CREATE TABLE IF NOT EXISTS agent_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
    user_id TEXT NOT NULL, version INTEGER NOT NULL, goal TEXT NOT NULL,
    plan_json TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS agent_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
    plan_version INTEGER NOT NULL, task_id TEXT NOT NULL, tool_name TEXT NOT NULL,
    instruction TEXT NOT NULL, status TEXT NOT NULL,
    result_json TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS agent_executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
    tool_name TEXT NOT NULL, input_json TEXT NOT NULL, output_json TEXT NOT NULL,
    success INTEGER NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS agent_reflections (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
    plan_version INTEGER NOT NULL, reflection_json TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_updated
ON chat_sessions(user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_conversation_session
ON conversation_history(session_id, id);
CREATE INDEX IF NOT EXISTS idx_inventory_user_status
ON ingredient_inventory(user_id, status);
CREATE INDEX IF NOT EXISTS idx_inventory_items_session_status
ON inventory_items(session_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_inventory_items_user_session
ON inventory_items(user_id, session_id);
CREATE INDEX IF NOT EXISTS idx_usage_log_recipe_session
ON ingredient_usage_log(recipe_session_id, id);
CREATE INDEX IF NOT EXISTS idx_recipe_history_user
ON recipe_history(user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_recipe_sessions_user_status
ON recipe_sessions(user_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_recipe_progress_session
ON recipe_progress(recipe_session_id, step_number);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.executescript(SCHEMA)

    def seed_recipes_from_index(self, index_path: str | Path) -> int:
        index_path = Path(index_path)
        if not index_path.exists():
            return 0
        data = json.loads(index_path.read_text(encoding="utf-8"))
        source = str(data.get("source", "Kho công thức cục bộ"))
        rows = [
            (str(recipe.get("title", "")).strip(), str(recipe.get("text", "")).strip(), source)
            for recipe in data.get("recipes", [])
            if str(recipe.get("title", "")).strip() and str(recipe.get("text", "")).strip()
        ]
        with self.connect() as connection:
            connection.executemany(
                "INSERT OR IGNORE INTO recipes(title,content,source) VALUES (?,?,?)",
                rows,
            )
        return len(rows)

    def seed_builtin_recipes(self) -> int:
        """Adds a small curated set for common conversational examples."""
        source = "Bộ công thức mẫu FridgeChef"
        recipes = [
            (
                "TRỨNG CHIÊN XÚC XÍCH",
                "Nguyên liệu: trứng, xúc xích, hành lá, tiêu. Cắt xúc xích, "
                "đánh trứng với hành và chiên vàng hai mặt.",
                source,
            ),
            (
                "XÚC XÍCH XÀO TRỨNG VÀ RAU",
                "Nguyên liệu: xúc xích, trứng, rau cải, hành. Xào rau và xúc "
                "xích trước, thêm trứng rồi đảo nhanh.",
                source,
            ),
            (
                "TRỨNG SỐT CÀ CHUA",
                "Nguyên liệu: trứng, cà chua, hành lá. Xào cà chua thành sốt, "
                "thêm trứng đã chiên và nêm vừa ăn.",
                source,
            ),
            (
                "BÒ XÀO CÀ CHUA",
                "Nguyên liệu: thịt bò, cà chua, hành tây. Xào nhanh thịt bò, "
                "thêm cà chua và hành tây, nêm vừa ăn.",
                source,
            ),
        ]
        with self.connect() as connection:
            connection.executemany(
                "INSERT OR IGNORE INTO recipes(title,content,source) VALUES (?,?,?)",
                recipes,
            )
        return len(recipes)

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        for attempt in range(4):
            try:
                with self.connect() as connection:
                    cursor = connection.execute(sql, params)
                    return int(cursor.lastrowid or 0)
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or attempt == 3:
                    raise
                time.sleep(0.05 * (2**attempt))
        return 0

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(sql, params).fetchall()]

    @staticmethod
    def dumps(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False)

    @staticmethod
    def loads(value: str | None, default: Any = None) -> Any:
        if not value:
            return default
        return json.loads(value)
