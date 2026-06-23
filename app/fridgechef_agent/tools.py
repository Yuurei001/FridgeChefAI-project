from __future__ import annotations

import json
import math
import re
import time
import unicodedata
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from .database import Database
from .memory import MemoryManager


def _normalize(text: str) -> set[str]:
    ascii_text = "".join(
        char
        for char in unicodedata.normalize("NFD", text.lower())
        if unicodedata.category(char) != "Mn"
    )
    return {word for word in re.findall(r"[a-z0-9]+", ascii_text) if len(word) > 1}


class AgentTool(ABC):
    name: str
    description: str

    @abstractmethod
    def run(self, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, AgentTool] = {}

    def register(self, tool: AgentTool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' đã được đăng ký.")
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return sorted(self._tools)

    def descriptions(self) -> list[dict[str, str]]:
        return [
            {"name": tool.name, "description": tool.description}
            for tool in self._tools.values()
        ]

    def execute(self, name: str, **kwargs: Any) -> dict[str, Any]:
        if name not in self._tools:
            return {"ok": False, "error": f"Tool không tồn tại: {name}"}
        try:
            return {"ok": True, **self._tools[name].run(**kwargs)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


class IngredientDetectorTool(AgentTool):
    name = "ingredient_detector"
    description = "Nhận diện nguyên liệu từ ảnh bằng mô hình thị giác."

    def __init__(self, reasoner):
        self.reasoner = reasoner

    def run(
        self,
        image_path: str | None = None,
        image_paths: list[str] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        paths = image_paths or ([image_path] if image_path else [])
        if not paths:
            return {"ingredients": [], "needs_input": "image"}
        merged: list[str] = []
        seen: set[str] = set()
        for path in paths:
            for ingredient in self.reasoner.detect_ingredients(path):
                key = ingredient.casefold()
                if key not in seen:
                    seen.add(key)
                    merged.append(ingredient)
        return {"ingredients": merged, "image_count": len(paths)}


class RecipeSearchTool(AgentTool):
    name = "recipe_search"
    description = "Truy hồi các công thức phù hợp từ chỉ mục sách nấu ăn cục bộ."

    def __init__(self, index_path: str | Path, database: Database | None = None):
        self.index_path = Path(index_path)
        self.database = database
        self._data: dict[str, Any] | None = None
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self.cache_ttl = 300.0

    def _load(self) -> dict[str, Any]:
        if self._data is None:
            rows = (
                self.database.query(
                    "SELECT title,content,source FROM recipes ORDER BY id"
                )
                if self.database
                else []
            )
            if rows:
                self._data = {
                    "source": rows[0]["source"],
                    "recipes": [
                        {"title": row["title"], "text": row["content"]}
                        for row in rows
                    ],
                }
            else:
                self._data = json.loads(self.index_path.read_text(encoding="utf-8"))
        return self._data

    def run(
        self,
        ingredients: list[str] | None = None,
        query: str = "",
        k: int = 3,
        exclude_titles: list[str] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        ingredients = ingredients or []
        exclude = {title.casefold() for title in (exclude_titles or [])}
        query_words = _normalize(" ".join(ingredients) or query)
        cache_key = json.dumps(
            [sorted(query_words), sorted(exclude), k], ensure_ascii=False
        )
        cached = self._cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < self.cache_ttl:
            return {**cached[1], "cache_hit": True}
        data = self._load()
        scored = []
        if not query_words:
            return {
                "recipes": [],
                "sources": [],
                "source_book": data.get("source", ""),
                "query_ingredients": ingredients,
            }
        for recipe in data.get("recipes", []):
            if str(recipe.get("title", "")).casefold() in exclude:
                continue
            title_words = _normalize(recipe.get("title", ""))
            text_words = _normalize(recipe.get("text", "")[:3000])
            overlap = len(query_words & text_words)
            title_bonus = 2 * len(query_words & title_words)
            ingredient_matches = sum(
                1
                for ingredient in ingredients
                if _normalize(ingredient)
                and _normalize(ingredient).issubset(title_words | text_words)
            )
            score = (overlap + title_bonus + 3 * ingredient_matches) / math.sqrt(
                max(1, len(query_words) * len(text_words))
            )
            if score > 0:
                scored.append((score, recipe))
        hits = sorted(scored, key=lambda item: item[0], reverse=True)[: max(1, k)]
        result = {
            "recipes": [
                {
                    "title": recipe.get("title", ""),
                    "text": recipe.get("text", "")[:1800],
                    "score": round(score, 4),
                }
                for score, recipe in hits
            ],
            "sources": [
                {"title": recipe.get("title", ""), "score": round(score, 4)}
                for score, recipe in hits
            ],
            "source_book": data.get("source", ""),
            "query_ingredients": ingredients,
            "cache_hit": False,
        }
        self._cache[cache_key] = (time.monotonic(), result)
        return result


class NutritionAnalyzerTool(AgentTool):
    name = "nutrition_analyzer"
    description = "Ước tính nhóm dinh dưỡng và cảnh báo cân bằng bữa ăn."

    PROTEINS = {"thịt", "bo", "bò", "ga", "gà", "ca", "cá", "trung", "trứng", "dau", "đậu", "tom"}
    VEGETABLES = {"rau", "ca chua", "cà chua", "carot", "cà rốt", "cai", "cải", "bi", "bí"}

    def run(self, ingredients: list[str] | None = None, **_: Any) -> dict[str, Any]:
        ingredients = ingredients or []
        normalized = " ".join(ingredients).lower()
        protein = any(item in normalized for item in self.PROTEINS)
        vegetables = any(item in normalized for item in self.VEGETABLES)
        notes = []
        if not protein:
            notes.append("Nên bổ sung nguồn đạm.")
        if not vegetables:
            notes.append("Nên bổ sung rau hoặc củ.")
        return {
            "has_protein": protein,
            "has_vegetables": vegetables,
            "assessment": notes or ["Nhóm nguyên liệu tương đối cân bằng."],
            "disclaimer": "Chỉ là ước tính, không thay thế tư vấn dinh dưỡng y khoa.",
        }


class UserHistoryTool(AgentTool):
    name = "user_history"
    description = "Đọc lịch sử món đã nấu để tránh gợi ý lặp lại."

    def __init__(self, memory: MemoryManager):
        self.memory = memory

    def run(self, user_id: str, **_: Any) -> dict[str, Any]:
        return {"history": self.memory.cooking_history(user_id)}


class RefrigeratorMemoryTool(AgentTool):
    name = "refrigerator_memory"
    description = "Đọc nguyên liệu của phiên hội thoại hiện tại."

    def __init__(self, memory: MemoryManager):
        self.memory = memory

    def run(
        self, user_id: str, session_id: str = "", **_: Any
    ) -> dict[str, Any]:
        inventory = self.memory.inventory(user_id, session_id)
        return {
            "inventory": inventory,
            "last_detected_ingredients": [
                str(item["ingredient"]) for item in inventory
            ],
        }


class PreferenceTool(AgentTool):
    name = "preference"
    description = "Đọc sở thích, chế độ ăn và dị ứng đã lưu của người dùng."

    def __init__(self, memory: MemoryManager):
        self.memory = memory

    def run(
        self,
        user_id: str,
        action: str = "read",
        key: str = "",
        value: str = "",
        preferences: dict[str, str] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        for preference_key, preference_value in (preferences or {}).items():
            if preference_key and preference_value:
                self.memory.set_preference(
                    user_id, str(preference_key), str(preference_value)
                )
        if action == "set" and key and value:
            self.memory.set_preference(user_id, key, value)
        return {
            "preferences": self.memory.preferences(user_id),
            "allergies": self.memory.get_long_term(user_id, "allergies", []),
        }


class InventoryTool(AgentTool):
    name = "inventory"
    description = "Đọc, thêm hoặc đánh dấu đã dùng các nguyên liệu trong tồn kho."

    def __init__(self, memory: MemoryManager):
        self.memory = memory

    def run(
        self,
        user_id: str,
        action: str = "read",
        ingredients: list[str] | None = None,
        ingredient_items: list[dict[str, Any]] | None = None,
        session_id: str = "",
        source: str = "chat",
        **_: Any,
    ) -> dict[str, Any]:
        ingredients = ingredients or []
        changed: list[str] = []
        if action == "add":
            changed = self.memory.add_ingredients(
                user_id,
                ingredients,
                session_id=session_id,
                source=source,
                ingredient_items=ingredient_items,
            )
        elif action in {"remove", "consume"}:
            changed = self.memory.remove_ingredients(
                user_id, ingredients, session_id=session_id
            )
        return {
            "action": action,
            "changed": changed,
            "inventory": self.memory.inventory(user_id, session_id),
        }


class MemoryTool(AgentTool):
    name = "memory"
    description = "Đọc memory hội thoại, tồn kho, sở thích và lịch sử nấu ăn."

    def __init__(self, memory: MemoryManager):
        self.memory = memory

    def run(self, user_id: str, session_id: str = "", **_: Any) -> dict[str, Any]:
        return {
            "memory": self.memory.context(user_id, session_id)
            if session_id
            else self.memory.memory_summary(user_id, session_id)
        }


class RecipeHistoryTool(AgentTool):
    name = "recipe_history"
    description = "Đọc hoặc ghi lịch sử món đã nấu để tránh đề xuất lặp lại."

    def __init__(self, memory: MemoryManager):
        self.memory = memory

    def run(
        self,
        user_id: str,
        session_id: str = "",
        action: str = "read",
        recipe_title: str = "",
        **_: Any,
    ) -> dict[str, Any]:
        recorded = ""
        if action == "record_previous":
            recipe_title = recipe_title or self.memory.last_recipe(user_id)
        if action in {"record", "record_previous"} and recipe_title:
            self.memory.record_recipe(user_id, session_id, recipe_title)
            recorded = recipe_title
        return {
            "recorded_recipe": recorded,
            "history": self.memory.cooking_history(user_id),
        }


class MealPlannerTool(AgentTool):
    name = "meal_planner"
    description = "Lập kế hoạch bữa ăn từ công thức, dinh dưỡng và sở thích."

    def run(
        self,
        recipes: list[dict[str, Any]] | None = None,
        nutrition: dict[str, Any] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        recipes = recipes or []
        return {
            "meal_plan": [
                {"priority": index + 1, "dish": recipe.get("title", "")}
                for index, recipe in enumerate(recipes[:3])
            ],
            "nutrition_note": (nutrition or {}).get("assessment", []),
        }


class DetectIngredientsTool(AgentTool):
    name = "detect_ingredients_tool"
    description = "Gọi mô hình thị giác nhận diện nguyên liệu từ ảnh/video và lưu vào memory."

    def __init__(self, reasoner, memory_manager):
        self.reasoner = reasoner
        self.memory = memory_manager

    def run(
        self,
        session_id: str,
        user_id: str,
        image_paths: list[str] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        from .session_manager import session_manager
        paths = image_paths or []
        if not paths:
            res = {"ingredients": [], "needs_input": "image", "ok": True}
            session_manager.append_tool_log(session_id, self.name, {"image_paths": paths}, res)
            return res
        
        merged: list[str] = []
        seen: set[str] = set()
        for path in paths:
            if self.reasoner and self.reasoner.available:
                try:
                    detected = self.reasoner.detect_ingredients(path)
                except Exception as e:
                    print(f"[DetectIngredientsTool] Error: {e}")
                    detected = []
            else:
                detected = []
            for ingredient in detected:
                key = ingredient.casefold()
                if key not in seen:
                    seen.add(key)
                    merged.append(ingredient)
        
        if merged:
            self.memory.remember_ingredients(session_id, user_id, merged)
            # Sync to JSON
            current_ingredients = [str(item["ingredient"]) for item in self.memory.inventory(user_id, session_id)]
            session_manager.save_ingredients(session_id, current_ingredients)

        res = {"ok": True, "ingredients": merged, "image_count": len(paths)}
        session_manager.append_tool_log(session_id, self.name, {"image_paths": paths}, res)
        return res


class IngredientMemoryTool(AgentTool):
    name = "ingredient_memory_tool"
    description = "Đọc danh sách nguyên liệu đã detect trong session hiện tại."

    def __init__(self, memory_manager):
        self.memory = memory_manager

    def run(self, session_id: str, user_id: str, **_: Any) -> dict[str, Any]:
        from .session_manager import session_manager
        inventory = self.memory.inventory(user_id, session_id)
        ingredients = [str(item["ingredient"]) for item in inventory]
        res = {"ok": True, "ingredients": ingredients}
        session_manager.append_tool_log(session_id, self.name, {}, res)
        return res


class RecipeGeneratorTool(AgentTool):
    name = "recipe_generator_tool"
    description = "Gợi ý món ăn dựa trên nguyên liệu, lịch sử chat và sở thích."

    def __init__(self, search_tool, reasoner):
        self.search_tool = search_tool
        self.reasoner = reasoner

    def run(
        self,
        session_id: str,
        user_id: str,
        ingredients: list[str] | None = None,
        query: str = "",
        preferences: dict[str, str] | None = None,
        history: list[dict[str, Any]] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        from .session_manager import session_manager
        ingredients = ingredients or []
        
        # Search recipe database
        search_res = self.search_tool.run(ingredients=ingredients, query=query, k=8)
        retrieved_recipes = search_res.get("recipes", [])
        
        # Filter by preferences & history
        exclude = {str(item.get("dish_name", "")).casefold() for item in (history or [])}
        avoid_pref = (preferences or {}).get("avoid", "").casefold()
        
        filtered_recipes = []
        for recipe in retrieved_recipes:
            title = str(recipe.get("title", ""))
            text = f"{title} {recipe.get('text', '')}".casefold()
            
            if avoid_pref and avoid_pref in text:
                continue
            if title.casefold() in exclude:
                continue
            filtered_recipes.append(recipe)
            
        res = {
            "ok": True,
            "recipes": filtered_recipes[:3],
            "source_book": search_res.get("source_book", "")
        }
        
        # Save recommendations as JSON list
        recommendations = [recipe.get("title") for recipe in res["recipes"]]
        path_rec = session_manager.get_session_path(session_id) / "recommendations.json"
        path_rec.write_text(json.dumps(recommendations, ensure_ascii=False), encoding="utf-8")
        
        session_manager.append_tool_log(session_id, self.name, {"ingredients": ingredients, "query": query}, res)
        return res


class RecipeValidationTool(AgentTool):
    name = "recipe_validation_tool"
    description = "Kiểm tra món ăn có phù hợp với nguyên liệu, thời gian, yêu cầu người dùng hay không."

    def run(
        self,
        session_id: str,
        recipes: list[dict[str, Any]] | None = None,
        preferences: dict[str, str] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        from .session_manager import session_manager
        recipes = recipes or []
        avoid = (preferences or {}).get("avoid", "").strip().casefold()
        
        validation_results = []
        valid = True
        errors = []
        
        for recipe in recipes:
            title = str(recipe.get("title", ""))
            text = f"{title} {recipe.get('text', '')}".casefold()
            
            if avoid and avoid in text:
                valid = False
                errors.append(f"Món '{title}' chứa nguyên liệu cần tránh: '{avoid}'")
                validation_results.append({"title": title, "valid": False, "reason": f"Chứa nguyên liệu cần tránh: {avoid}"})
            else:
                validation_results.append({"title": title, "valid": True})
                
        res = {"ok": valid, "valid": valid, "errors": errors, "validation_results": validation_results}
        session_manager.append_tool_log(session_id, self.name, {"recipes": [r.get("title") for r in recipes]}, res)
        return res


class MemoryWriterTool(AgentTool):
    name = "memory_writer_tool"
    description = "Ghi chat history, kết quả detect, kết quả gợi ý, trạng thái agent vào session."

    def __init__(self, memory_manager):
        self.memory = memory_manager

    def run(
        self,
        session_id: str,
        user_id: str,
        role: str | None = None,
        content: str | None = None,
        state: dict[str, Any] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        from .session_manager import session_manager
        if role and content:
            self.memory.add_message(session_id, user_id, role, content)
            history = self.memory.conversation(session_id, 100)
            session_manager.save_chat_history(session_id, history)
            
        if state:
            session_manager.save_agent_state(session_id, state)
            
        res = {"ok": True, "message": "Saved memory successfully"}
        session_manager.append_tool_log(session_id, self.name, {"role": role, "state": state}, res)
        return res


class MemoryReaderTool(AgentTool):
    name = "memory_reader_tool"
    description = "Đọc memory của session hiện tại để làm context cho agent."

    def __init__(self, memory_manager):
        self.memory = memory_manager

    def run(self, session_id: str, user_id: str, **_: Any) -> dict[str, Any]:
        from .session_manager import session_manager
        context = self.memory.context(user_id, session_id)
        res = {"ok": True, "context": context}
        session_manager.append_tool_log(session_id, self.name, {}, res)
        return res


class FallbackResponseTool(AgentTool):
    name = "fallback_response_tool"
    description = "Trả lời tự nhiên khi câu hỏi ngoài phạm vi hoặc thiếu dữ liệu."

    def __init__(self, reasoner):
        self.reasoner = reasoner

    def run(self, session_id: str, goal: str, **_: Any) -> dict[str, Any]:
        from .session_manager import session_manager
        reply = "Hiện tại phiên làm việc này chưa có nguyên liệu trong tủ lạnh. Bạn có thể chụp ảnh hoặc nhập nguyên liệu thủ công để mình gợi ý món ăn nhé!"
        if self.reasoner and self.reasoner.available:
            try:
                reply = self.reasoner.generate_text(
                    f"Bạn là trợ lý nấu ăn FridgeChef AI. Người dùng hỏi một câu ngoài phạm vi nấu ăn hoặc chưa có nguyên liệu. "
                    f"Câu hỏi: '{goal}'. Hãy phản hồi tự nhiên bằng tiếng Việt, hướng dẫn họ cung cấp nguyên liệu hoặc giải thích thân thiện."
                )
            except Exception:
                pass
        res = {"ok": True, "reply": reply}
        session_manager.append_tool_log(session_id, self.name, {"goal": goal}, res)
        return res

