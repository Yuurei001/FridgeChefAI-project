from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any

from .database import Database
from .models import Plan, Reflection, Task


class MemoryManager:
    def __init__(self, database: Database):
        self.db = database
        from .cooking import CookingSessionManager

        self.cooking = CookingSessionManager(database)

    def ensure_user(self, user_id: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO users(id) VALUES (?)", (user_id,))

    def ensure_session(self, session_id: str, user_id: str, title: str = "") -> None:
        self.ensure_user(user_id)
        self.db.execute(
            """INSERT OR IGNORE INTO chat_sessions(id,user_id,title)
               VALUES (?,?,?)""",
            (session_id, user_id, title.strip()[:80] or "Cuộc trò chuyện mới"),
        )

    def latest_session_id(self, user_id: str) -> str:
        rows = self.db.query(
            """SELECT id FROM chat_sessions WHERE user_id=?
               ORDER BY updated_at DESC LIMIT 1""",
            (user_id,),
        )
        return str(rows[0]["id"]) if rows else ""

    def start_new_session(self, user_id: str) -> str:
        self.ensure_user(user_id)
        self.db.execute(
            """UPDATE inventory_items SET status='cleared',
               updated_at=CURRENT_TIMESTAMP
               WHERE user_id=? AND status='available'""",
            (user_id,),
        )
        self.db.execute(
            """UPDATE ingredient_inventory SET status='cleared',
               updated_at=CURRENT_TIMESTAMP
               WHERE user_id=? AND status='available'""",
            (user_id,),
        )
        self.db.execute(
            """UPDATE recipe_sessions SET status='paused',
               updated_at=CURRENT_TIMESTAMP
               WHERE user_id=? AND status='active'""",
            (user_id,),
        )
        self.db.execute(
            "DELETE FROM memory_store WHERE user_id=? AND memory_key='last_detected_ingredients'",
            (user_id,),
        )
        session_id = uuid.uuid4().hex
        self.ensure_session(session_id, user_id)
        return session_id

    def reset_session(self, user_id: str, session_id: str) -> None:
        self.db.execute(
            """UPDATE inventory_items SET status='cleared',
               updated_at=CURRENT_TIMESTAMP
               WHERE user_id=? AND session_id=? AND status='available'""",
            (user_id, session_id),
        )
        self.db.execute(
            """UPDATE recipe_sessions SET status='paused',
               updated_at=CURRENT_TIMESTAMP
               WHERE user_id=? AND chat_session_id=? AND status='active'""",
            (user_id, session_id),
        )
        for table in (
            "conversation_history",
            "detected_ingredients",
            "agent_plans",
            "agent_tasks",
            "agent_executions",
            "agent_reflections",
        ):
            self.db.execute(f"DELETE FROM {table} WHERE session_id=?", (session_id,))
        self.db.execute(
            """UPDATE chat_sessions SET title='Cuộc trò chuyện mới',
               updated_at=CURRENT_TIMESTAMP WHERE id=? AND user_id=?""",
            (session_id, user_id),
        )

    def add_message(self, session_id: str, user_id: str, role: str, content: str) -> None:
        self.ensure_session(session_id, user_id)
        self.db.execute(
            "INSERT INTO conversation_history(session_id,user_id,role,content) VALUES (?,?,?,?)",
            (session_id, user_id, role, content),
        )
        if role == "user":
            rows = self.db.query(
                "SELECT title FROM chat_sessions WHERE id=?",
                (session_id,),
            )
            if rows and rows[0]["title"] == "Cuộc trò chuyện mới":
                title = " ".join(content.split())[:60]
                self.db.execute(
                    """UPDATE chat_sessions SET title=?,updated_at=CURRENT_TIMESTAMP
                       WHERE id=?""",
                    (title or "Cuộc trò chuyện mới", session_id),
                )
        else:
            self.db.execute(
                "UPDATE chat_sessions SET updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (session_id,),
            )

    def list_sessions(self, user_id: str, limit: int = 30) -> list[dict[str, Any]]:
        self.ensure_user(user_id)
        return self.db.query(
            """SELECT id,title,created_at,updated_at FROM chat_sessions
               WHERE user_id=? ORDER BY updated_at DESC LIMIT ?""",
            (user_id, limit),
        )

    def conversation(self, session_id: str, limit: int = 12) -> list[dict[str, Any]]:
        rows = self.db.query(
            """SELECT role, content, created_at FROM conversation_history
               WHERE session_id=? ORDER BY id DESC LIMIT ?""",
            (session_id, limit),
        )
        return list(reversed(rows))

    def set_long_term(self, user_id: str, key: str, value: Any) -> None:
        self.db.execute(
            """INSERT INTO memory_store(user_id,memory_key,memory_value)
               VALUES (?,?,?) ON CONFLICT(user_id,memory_key)
               DO UPDATE SET memory_value=excluded.memory_value,
                             updated_at=CURRENT_TIMESTAMP""",
            (user_id, key, self.db.dumps(value)),
        )

    def get_long_term(self, user_id: str, key: str, default: Any = None) -> Any:
        rows = self.db.query(
            "SELECT memory_value FROM memory_store WHERE user_id=? AND memory_key=?",
            (user_id, key),
        )
        return self.db.loads(rows[0]["memory_value"], default) if rows else default

    def context(self, user_id: str, session_id: str) -> dict[str, Any]:
        return {
            "conversation": self.conversation(session_id),
            "profile": self.get_long_term(user_id, "profile", {}),
            "allergies": self.get_long_term(user_id, "allergies", []),
            "preferences": self.preferences(user_id),
            "inventory": self.inventory(user_id, session_id),
            "history": self.cooking_history(user_id),
            "last_recommendations": self.get_long_term(
                user_id, "last_recommendations", []
            ),
            "active_cooking_session": self.cooking.active(user_id, session_id),
        }

    def preferences(self, user_id: str) -> dict[str, str]:
        return {
            row["preference_key"]: row["preference_value"]
            for row in self.db.query(
                "SELECT preference_key,preference_value FROM user_preferences WHERE user_id=?",
                (user_id,),
            )
        }

    @staticmethod
    def normalize_ingredient_name(value: str) -> str:
        text = " ".join(str(value).strip().split()).casefold()
        text = "".join(
            char
            for char in unicodedata.normalize("NFD", text)
            if unicodedata.category(char) != "Mn"
        )
        aliases = {
            "egg": "trung",
            "eggs": "trung",
            "sausage": "xuc xich",
            "sausages": "xuc xich",
            "tomato": "ca chua",
            "tomatoes": "ca chua",
            "scallion": "hanh la",
            "spring onion": "hanh la",
        }
        return aliases.get(text, text)

    @staticmethod
    def _number(value: Any, default: float = 1.0) -> float:
        try:
            return max(0.0, float(str(value).replace(",", ".")))
        except (TypeError, ValueError):
            match = re.search(r"\d+(?:[.,]\d+)?", str(value))
            return float(match.group().replace(",", ".")) if match else default

    @staticmethod
    def _display_quantity(quantity: float, unit: str) -> str:
        number = str(int(quantity)) if quantity.is_integer() else f"{quantity:g}"
        return f"{number} {unit}".strip()

    def inventory(
        self, user_id: str, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        session_id = session_id or self.latest_session_id(user_id)
        if not session_id:
            return []
        rows = self.db.query(
            """SELECT ingredient,quantity,unit,source,updated_at
               FROM inventory_items
               WHERE user_id=? AND session_id=? AND status='available'
                     AND quantity>0
               ORDER BY updated_at DESC""",
            (user_id, session_id),
        )
        if rows:
            for row in rows:
                quantity = float(row["quantity"])
                row["display_quantity"] = self._display_quantity(
                    quantity, str(row.get("unit", ""))
                )
            return rows
        legacy = self.db.query(
            """SELECT ingredient,quantity,source,updated_at
               FROM ingredient_inventory
               WHERE user_id=? AND status='available'
               ORDER BY updated_at DESC""",
            (user_id,),
        )
        if legacy:
            self.add_ingredients(
                user_id,
                [str(row["ingredient"]) for row in legacy],
                session_id=session_id,
                source="legacy",
            )
            self.db.execute(
                """UPDATE ingredient_inventory SET status='migrated',
                   updated_at=CURRENT_TIMESTAMP
                   WHERE user_id=? AND status='available'""",
                (user_id,),
            )
            return self.inventory(user_id, session_id)
        return []

    def add_ingredients(
        self,
        user_id: str,
        ingredients: list[str],
        session_id: str | None = None,
        source: str = "chat",
        quantity: str = "",
        ingredient_items: list[dict[str, Any]] | None = None,
    ) -> list[str]:
        self.ensure_user(user_id)
        session_id = session_id or self.latest_session_id(user_id)
        if not session_id:
            session_id = uuid.uuid4().hex
            self.ensure_session(session_id, user_id)
        structured = {
            self.normalize_ingredient_name(str(item.get("name", ""))): item
            for item in (ingredient_items or [])
            if item.get("name")
        }
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in ingredients:
            ingredient = " ".join(str(item).strip().split())
            key = ingredient.casefold()
            if not ingredient or key in seen:
                continue
            seen.add(key)
            cleaned.append(ingredient)
            item = structured.get(self.normalize_ingredient_name(ingredient), {})
            item_quantity = self._number(item.get("quantity", quantity or 1))
            item_unit = str(item.get("unit", "")).strip()
            self.db.execute(
                """INSERT INTO inventory_items(
                       user_id,session_id,ingredient,quantity,unit,status,source
                   ) VALUES (?,?,?,?,?,'available',?)
                   ON CONFLICT(session_id,ingredient) DO UPDATE SET
                       quantity=excluded.quantity,
                       unit=excluded.unit,status='available',source=excluded.source,
                       updated_at=CURRENT_TIMESTAMP""",
                (
                    user_id,
                    session_id,
                    ingredient,
                    item_quantity,
                    item_unit,
                    source,
                ),
            )
        return cleaned

    def remove_ingredients(
        self, user_id: str, ingredients: list[str], session_id: str | None = None
    ) -> list[str]:
        session_id = session_id or self.latest_session_id(user_id)
        removed: list[str] = []
        for item in ingredients:
            ingredient = " ".join(str(item).strip().split())
            if not ingredient:
                continue
            self.db.execute(
                """UPDATE inventory_items SET status='consumed',quantity=0,
                   updated_at=CURRENT_TIMESTAMP
                   WHERE user_id=? AND session_id=?
                         AND ingredient=? COLLATE NOCASE""",
                (user_id, session_id, ingredient),
            )
            removed.append(ingredient)
        return removed

    def cooking_history(self, user_id: str, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.db.query(
            """SELECT recipe_title AS dish_name,cooked_at,NULL AS rating
               FROM recipe_history WHERE user_id=? AND action='cooked'
               ORDER BY id DESC LIMIT ?""",
            (user_id, limit),
        )
        return rows or self.db.query(
            """SELECT dish_name,cooked_at,rating FROM cooking_history
               WHERE user_id=? ORDER BY id DESC LIMIT ?""",
            (user_id, limit),
        )

    def record_recipe(
        self,
        user_id: str,
        session_id: str,
        recipe_title: str,
        action: str = "cooked",
    ) -> None:
        title = " ".join(recipe_title.strip().split())
        if not title:
            return
        self.db.execute(
            """INSERT INTO recipe_history(user_id,session_id,recipe_title,action)
               VALUES (?,?,?,?)""",
            (user_id, session_id, title, action),
        )

    def last_recipe(self, user_id: str) -> str:
        rows = self.db.query(
            """SELECT recipe_title FROM recipe_history
               WHERE user_id=? ORDER BY id DESC LIMIT 1""",
            (user_id,),
        )
        if rows:
            return str(rows[0]["recipe_title"])
        recommendations = self.get_long_term(user_id, "last_recommendations", [])
        return str(recommendations[0]) if recommendations else ""

    def set_last_recommendations(self, user_id: str, titles: list[str]) -> None:
        self.set_long_term(user_id, "last_recommendations", titles[:5])

    def save_recipe(
        self, user_id: str, title: str, recipe: dict[str, Any] | None = None
    ) -> None:
        self.db.execute(
            """INSERT INTO saved_recipes(user_id,recipe_title,recipe_json)
               VALUES (?,?,?) ON CONFLICT(user_id,recipe_title)
               DO UPDATE SET recipe_json=excluded.recipe_json""",
            (user_id, title, self.db.dumps(recipe or {})),
        )

    def saved_recipes(self, user_id: str) -> list[dict[str, Any]]:
        return self.db.query(
            """SELECT recipe_title,recipe_json,created_at FROM saved_recipes
               WHERE user_id=? ORDER BY id DESC""",
            (user_id,),
        )

    def set_preference(self, user_id: str, key: str, value: str) -> None:
        self.ensure_user(user_id)
        self.db.execute(
            """INSERT INTO user_preferences(user_id,preference_key,preference_value)
               VALUES (?,?,?) ON CONFLICT(user_id,preference_key)
               DO UPDATE SET preference_value=excluded.preference_value""",
            (user_id, key, value),
        )

    def remember_ingredients(
        self, session_id: str, user_id: str, ingredients: list[str]
    ) -> None:
        for ingredient in ingredients:
            self.db.execute(
                """INSERT INTO detected_ingredients(session_id,user_id,ingredient)
                   VALUES (?,?,?)""",
                (session_id, user_id, ingredient),
            )
        self.add_ingredients(
            user_id, ingredients, session_id=session_id, source="image"
        )

    def save_plan(self, session_id: str, user_id: str, plan: Plan) -> None:
        self.db.execute(
            """INSERT INTO agent_plans(session_id,user_id,version,goal,plan_json)
               VALUES (?,?,?,?,?)""",
            (session_id, user_id, plan.version, plan.goal, self.db.dumps(plan.to_dict())),
        )

    def save_task(self, session_id: str, version: int, task: Task) -> None:
        self.db.execute(
            """INSERT INTO agent_tasks(session_id,plan_version,task_id,tool_name,
               instruction,status,result_json) VALUES (?,?,?,?,?,?,?)""",
            (
                session_id,
                version,
                task.id,
                task.tool,
                task.instruction,
                task.status,
                self.db.dumps(task.result) if task.result is not None else None,
            ),
        )

    def save_execution(
        self,
        session_id: str,
        tool: str,
        arguments: dict[str, Any],
        result: dict[str, Any],
    ) -> None:
        self.db.execute(
            """INSERT INTO agent_executions(session_id,tool_name,input_json,
               output_json,success) VALUES (?,?,?,?,?)""",
            (
                session_id,
                tool,
                self.db.dumps(arguments),
                self.db.dumps(result),
                int(bool(result.get("ok", True))),
            ),
        )

    def save_reflection(
        self, session_id: str, version: int, reflection: Reflection
    ) -> None:
        self.db.execute(
            """INSERT INTO agent_reflections(session_id,plan_version,reflection_json)
               VALUES (?,?,?)""",
            (session_id, version, self.db.dumps(reflection.to_dict())),
        )

    def session_snapshot(self, session_id: str) -> dict[str, Any]:
        return {
            "conversation": self.conversation(session_id, 100),
            "plans": self.db.query(
                "SELECT version,goal,plan_json,created_at FROM agent_plans WHERE session_id=?",
                (session_id,),
            ),
            "executions": self.db.query(
                """SELECT tool_name,input_json,output_json,success,created_at
                   FROM agent_executions WHERE session_id=?""",
                (session_id,),
            ),
            "reflections": self.db.query(
                """SELECT plan_version,reflection_json,created_at
                   FROM agent_reflections WHERE session_id=?""",
                (session_id,),
            ),
        }

    def memory_summary(
        self, user_id: str, session_id: str | None = None
    ) -> dict[str, Any]:
        session_id = session_id or self.latest_session_id(user_id)
        return {
            "session_id": session_id,
            "inventory": self.inventory(user_id, session_id),
            "recent_recipes": self.cooking_history(user_id, 8),
            "preferences": self.preferences(user_id),
            "saved_recipes": self.saved_recipes(user_id),
            "active_cooking_session": self.cooking.active(user_id, session_id),
            "cooking_sessions": self.cooking.list(user_id, 8),
            "memory_scope": {
                "session": [
                    "inventory",
                    "conversation",
                    "active_cooking_session",
                    "cooking_progress",
                ],
                "long_term": [
                    "preferences",
                    "allergies",
                    "recent_recipes",
                    "saved_recipes",
                ],
            },
        }
