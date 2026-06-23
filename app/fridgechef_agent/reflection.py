from __future__ import annotations

from typing import Any

from .models import Reflection


class ReflectionEngine:
    def evaluate(
        self,
        goal: str,
        results: dict[str, dict[str, Any]],
        replan_count: int,
        max_replans: int,
        intent: str = "recommend_recipe",
    ) -> Reflection:
        failures = [
            f"{name}: {result.get('error', 'không rõ lỗi')}"
            for name, result in results.items()
            if not result.get("ok", True)
        ]
        if failures and replan_count < max_replans:
            return Reflection(False, True, "; ".join(failures), [])

        # Check validation errors from recipe_validation_tool
        val_res = results.get("recipe_validation_tool", {})
        if val_res and not val_res.get("valid", True):
            errors = val_res.get("errors", [])
            err_msg = "; ".join(errors) if errors else "Món ăn không đạt yêu cầu xác thực."
            if replan_count < max_replans:
                return Reflection(False, True, f"Xác thực thất bại: {err_msg}", [])

        if intent in {"inventory_query", "set_preference", "out_of_scope"}:
            return Reflection(
                not failures,
                False,
                "Yêu cầu đã được xử lý bằng memory và tool chuyên trách.",
            )

        ingredients = results.get("detect_ingredients_tool", {}).get("ingredients", [])
        ingredients += results.get("ingredient_detector", {}).get("ingredients", [])
        ingredients += results.get("ingredient_memory_tool", {}).get("ingredients", [])
        ingredients += results.get("text_input", {}).get("ingredients", [])
        inventory = results.get("inventory", {}).get("inventory", [])
        session_memory = results.get("refrigerator_memory", {}).get(
            "last_detected_ingredients", []
        )
        recipes = results.get("recipe_generator_tool", {}).get("recipes", [])
        if not recipes:
            recipes = results.get("recipe_search", {}).get("recipes", [])

        missing: list[str] = []
        if not ingredients and not inventory and not session_memory:
            missing.append("nguyên liệu hoặc ảnh tủ lạnh")
        if not recipes:
            missing.append("công thức phù hợp")
        if missing:
            return Reflection(
                False,
                replan_count < max_replans,
                "Chưa đủ dữ liệu để trả lời đáng tin cậy.",
                missing,
            )
        return Reflection(
            True,
            False,
            "Đã có mục tiêu, memory, công thức và kết quả tool để trả lời.",
        )
