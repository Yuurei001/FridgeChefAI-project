from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any

from .database import Database


CURATED_RECIPES: dict[str, dict[str, Any]] = {
    "TRỨNG CHIÊN XÚC XÍCH": {
        "duration_minutes": 15,
        "difficulty": "Dễ",
        "servings": 2,
        "ingredients": [
            {"name": "Trứng", "quantity": "2 quả"},
            {"name": "Xúc xích", "quantity": "2 cây"},
            {"name": "Hành lá", "quantity": "1 nhánh"},
            {"name": "Dầu ăn, nước mắm, tiêu", "quantity": "vừa đủ"},
        ],
        "steps": [
            "Cắt xúc xích thành lát mỏng và thái nhỏ hành lá.",
            "Đập trứng vào tô, thêm hành lá, một ít nước mắm và tiêu.",
            "Đánh đều hỗn hợp trứng trong khoảng 30 giây.",
            "Làm nóng chảo với một ít dầu rồi áp chảo xúc xích.",
            "Đổ trứng vào chảo, dàn đều và chiên trên lửa vừa.",
            "Lật hoặc gập trứng khi mặt dưới vàng, nấu chín rồi tắt bếp.",
        ],
    },
    "TRỨNG SỐT CÀ CHUA": {
        "duration_minutes": 20,
        "difficulty": "Dễ",
        "servings": 2,
        "ingredients": [
            {"name": "Trứng", "quantity": "2 quả"},
            {"name": "Cà chua", "quantity": "2 quả"},
            {"name": "Hành lá", "quantity": "1 nhánh"},
            {"name": "Dầu ăn, muối, nước mắm", "quantity": "vừa đủ"},
        ],
        "steps": [
            "Rửa cà chua, bỏ cuống và cắt múi cau; thái nhỏ hành lá.",
            "Đập trứng vào tô, nêm nhẹ và đánh đều.",
            "Chiên trứng vừa chín tới rồi cho ra đĩa.",
            "Xào cà chua với một ít dầu và muối đến khi mềm.",
            "Cho trứng vào sốt cà chua, đảo nhẹ và nêm lại.",
            "Rắc hành lá, tắt bếp và dùng khi còn nóng.",
        ],
    },
    "XÚC XÍCH XÀO TRỨNG VÀ RAU": {
        "duration_minutes": 20,
        "difficulty": "Dễ",
        "servings": 2,
        "ingredients": [
            {"name": "Xúc xích", "quantity": "2 cây"},
            {"name": "Trứng", "quantity": "2 quả"},
            {"name": "Rau cải", "quantity": "150 g"},
            {"name": "Hành, dầu ăn, gia vị", "quantity": "vừa đủ"},
        ],
        "steps": [
            "Rửa rau, để ráo; cắt xúc xích và hành thành miếng vừa ăn.",
            "Đập trứng vào tô và đánh đều.",
            "Xào xúc xích đến khi xém nhẹ rồi cho rau vào.",
            "Đảo rau trên lửa lớn đến khi vừa chín.",
            "Đổ trứng vào chảo, đảo nhanh để trứng bám đều nguyên liệu.",
            "Nêm vừa ăn, tắt bếp và dọn món.",
        ],
    },
}


def _sentence_parts(text: str) -> list[str]:
    return [
        " ".join(part.split()).strip(" .;:-")
        for part in re.split(r"(?<=[.!?])\s+|[\r\n]+", text)
        if " ".join(part.split()).strip(" .;:-")
    ]


class CookingSessionManager:
    def __init__(self, database: Database):
        self.db = database

    def build_recipe(self, recipe: dict[str, Any]) -> dict[str, Any]:
        title = " ".join(str(recipe.get("title", "Món ăn")).split())
        curated = CURATED_RECIPES.get(title.upper())
        if curated:
            return {
                "title": title,
                "source": recipe.get("source", "FridgeChef"),
                **curated,
            }

        text = " ".join(str(recipe.get("text", recipe.get("content", ""))).split())
        ingredient_text = text
        if "nguyên liệu:" in text.casefold():
            ingredient_text = re.split(
                r"nguyên liệu\s*:", text, maxsplit=1, flags=re.IGNORECASE
            )[1].split(".", 1)[0]
        ingredient_names = [
            item.strip(" .")
            for item in re.split(r"[,;]", ingredient_text)
            if item.strip(" .")
        ][:8]
        ingredients = [
            {"name": item, "quantity": "vừa đủ"} for item in ingredient_names
        ] or [{"name": "Nguyên liệu theo công thức", "quantity": "vừa đủ"}]

        sentences = _sentence_parts(text)
        action_sentences = [
            sentence
            for sentence in sentences
            if any(
                verb in sentence.casefold()
                for verb in (
                    "cắt",
                    "rửa",
                    "đánh",
                    "xào",
                    "chiên",
                    "nấu",
                    "thêm",
                    "cho ",
                    "trộn",
                    "nêm",
                )
            )
        ]
        steps = action_sentences[:7]
        if len(steps) < 3:
            steps = [
                "Chuẩn bị và sơ chế toàn bộ nguyên liệu theo danh sách.",
                f"Chế biến phần nguyên liệu chính của món {title} trên lửa vừa.",
                "Kết hợp các nguyên liệu, nêm vừa ăn và kiểm tra độ chín.",
                "Tắt bếp, trình bày món ăn và dùng khi còn nóng.",
            ]
        return {
            "title": title,
            "source": recipe.get("source", "Kho công thức FridgeChef"),
            "duration_minutes": max(15, min(60, len(steps) * 5)),
            "difficulty": "Trung bình" if len(steps) > 5 else "Dễ",
            "servings": 2,
            "ingredients": ingredients,
            "steps": steps,
        }

    def create(
        self,
        user_id: str,
        recipe: dict[str, Any],
        chat_session_id: str | None = None,
    ) -> dict[str, Any]:
        normalized = self.build_recipe(recipe)
        session_id = uuid.uuid4().hex
        self.db.execute("INSERT OR IGNORE INTO users(id) VALUES (?)", (user_id,))
        self.db.execute(
            """UPDATE recipe_sessions SET status='paused',
               updated_at=CURRENT_TIMESTAMP
               WHERE user_id=? AND status='active'""",
            (user_id,),
        )
        self.db.execute(
            """INSERT INTO recipe_sessions(
                   id,user_id,chat_session_id,recipe_title,recipe_json,status,current_step
               ) VALUES (?,?,?,?,?,'active',1)""",
            (
                session_id,
                user_id,
                chat_session_id,
                normalized["title"],
                self.db.dumps(normalized),
            ),
        )
        for index, instruction in enumerate(normalized["steps"], 1):
            self.db.execute(
                """INSERT INTO recipe_progress(
                       recipe_session_id,step_number,instruction,status
                   ) VALUES (?,?,?,'pending')""",
                (session_id, index, instruction),
            )
        return self.get(session_id)

    def get(self, session_id: str) -> dict[str, Any]:
        rows = self.db.query(
            """SELECT id,user_id,chat_session_id,recipe_title,recipe_json,status,
                      current_step,started_at,updated_at,completed_at
               FROM recipe_sessions WHERE id=?""",
            (session_id,),
        )
        if not rows:
            return {}
        session = rows[0]
        session["recipe"] = self.db.loads(session.pop("recipe_json"), {})
        session["steps"] = self.db.query(
            """SELECT step_number,instruction,status,completed_at
               FROM recipe_progress WHERE recipe_session_id=?
               ORDER BY step_number""",
            (session_id,),
        )
        session["completed_steps"] = sum(
            step["status"] == "completed" for step in session["steps"]
        )
        session["total_steps"] = len(session["steps"])
        session["progress_percent"] = round(
            100 * session["completed_steps"] / max(1, session["total_steps"])
        )
        return session

    def active(
        self, user_id: str, chat_session_id: str | None = None
    ) -> dict[str, Any]:
        sql = """SELECT id FROM recipe_sessions
                 WHERE user_id=? AND status IN ('active','paused')"""
        params: tuple[Any, ...] = (user_id,)
        if chat_session_id:
            sql += " AND chat_session_id=?"
            params += (chat_session_id,)
        sql += """ ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END,
                           updated_at DESC LIMIT 1"""
        rows = self.db.query(sql, params)
        return self.get(str(rows[0]["id"])) if rows else {}

    def list(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.db.query(
            """SELECT id FROM recipe_sessions WHERE user_id=?
               ORDER BY updated_at DESC LIMIT ?""",
            (user_id, limit),
        )
        return [self.get(str(row["id"])) for row in rows]

    def complete_step(self, session_id: str, step_number: int) -> dict[str, Any]:
        session = self.get(session_id)
        if not session:
            return {}
        if session["status"] == "completed":
            return session
        current = int(session["current_step"])
        if step_number > current:
            raise ValueError("Hãy hoàn thành các bước theo đúng thứ tự.")
        self.db.execute(
            """UPDATE recipe_progress SET status='completed',
               completed_at=COALESCE(completed_at,CURRENT_TIMESTAMP)
               WHERE recipe_session_id=? AND step_number=?""",
            (session_id, step_number),
        )
        total = int(session["total_steps"])
        if step_number >= total:
            with self.db.connect() as connection:
                connection.execute(
                    """UPDATE recipe_sessions SET status='completed',
                       current_step=?,updated_at=CURRENT_TIMESTAMP,
                       completed_at=CURRENT_TIMESTAMP WHERE id=?""",
                    (total, session_id),
                )
                existing = connection.execute(
                    """SELECT id FROM recipe_history
                       WHERE user_id=? AND session_id=? AND recipe_title=?
                             AND action='cooked' LIMIT 1""",
                    (
                        session["user_id"],
                        session_id,
                        session["recipe_title"],
                    ),
                ).fetchone()
                if not existing:
                    connection.execute(
                        """INSERT INTO recipe_history(
                               user_id,session_id,recipe_title,action
                           ) VALUES (?,?,?,'cooked')""",
                        (
                            session["user_id"],
                            session_id,
                            session["recipe_title"],
                        ),
                    )
                self._consume_inventory(connection, session)
        else:
            self.db.execute(
                """UPDATE recipe_sessions SET status='active',
                   current_step=?,updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                (max(current, step_number + 1), session_id),
            )
        return self.get(session_id)

    @staticmethod
    def _normalize_name(value: str) -> str:
        text = " ".join(str(value).strip().split()).casefold()
        return "".join(
            char
            for char in unicodedata.normalize("NFD", text)
            if unicodedata.category(char) != "Mn"
        )

    @staticmethod
    def _quantity(value: Any) -> float:
        match = re.search(r"\d+(?:[.,]\d+)?", str(value))
        return float(match.group().replace(",", ".")) if match else 1.0

    def _consume_inventory(self, connection, session: dict[str, Any]) -> None:
        chat_session_id = str(session.get("chat_session_id") or "")
        if not chat_session_id:
            return
        existing_logs = connection.execute(
            """SELECT 1 FROM ingredient_usage_log
               WHERE recipe_session_id=? LIMIT 1""",
            (session["id"],),
        ).fetchone()
        if existing_logs:
            return
        inventory = connection.execute(
            """SELECT id,ingredient,quantity,unit FROM inventory_items
               WHERE user_id=? AND session_id=? AND status='available'
                     AND quantity>0""",
            (session["user_id"], chat_session_id),
        ).fetchall()
        by_name = {
            self._normalize_name(row["ingredient"]): row for row in inventory
        }
        for recipe_item in session.get("recipe", {}).get("ingredients", []):
            requested_name = str(recipe_item.get("name", "")).strip()
            row = by_name.get(self._normalize_name(requested_name))
            if not row:
                continue
            before = float(row["quantity"])
            requested = self._quantity(recipe_item.get("quantity", 1))
            used = min(before, requested)
            after = max(0.0, before - used)
            status = "consumed" if after <= 0 else "available"
            connection.execute(
                """UPDATE inventory_items SET quantity=?,status=?,
                   updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                (after, status, row["id"]),
            )
            connection.execute(
                """INSERT INTO ingredient_usage_log(
                       user_id,session_id,recipe_session_id,ingredient,
                       quantity_used,unit,quantity_before,quantity_after
                   ) VALUES (?,?,?,?,?,?,?,?)""",
                (
                    session["user_id"],
                    chat_session_id,
                    session["id"],
                    row["ingredient"],
                    used,
                    row["unit"],
                    before,
                    after,
                ),
            )

    def pause(self, session_id: str) -> dict[str, Any]:
        self.db.execute(
            """UPDATE recipe_sessions SET status='paused',
               updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND status<>'completed'""",
            (session_id,),
        )
        return self.get(session_id)

    def resume(self, session_id: str, restart: bool = False) -> dict[str, Any]:
        if restart:
            self.db.execute(
                """UPDATE recipe_progress SET status='pending',completed_at=NULL
                   WHERE recipe_session_id=?""",
                (session_id,),
            )
            self.db.execute(
                """UPDATE recipe_sessions SET status='active',current_step=1,
                   started_at=CURRENT_TIMESTAMP,updated_at=CURRENT_TIMESTAMP,
                   completed_at=NULL WHERE id=?""",
                (session_id,),
            )
        else:
            self.db.execute(
                """UPDATE recipe_sessions SET status='active',
                   updated_at=CURRENT_TIMESTAMP
                   WHERE id=? AND status<>'completed'""",
                (session_id,),
            )
        return self.get(session_id)
