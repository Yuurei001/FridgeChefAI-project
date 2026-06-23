from __future__ import annotations

from typing import Any


class ResponseGenerator:
    def __init__(self, reasoner):
        self.reasoner = reasoner

    def generate(
        self,
        goal: str,
        intent: dict[str, Any],
        context: dict[str, Any],
        ingredients: list[str],
        recipes: list[dict[str, Any]],
        nutrition: dict[str, Any],
        recorded_recipe: str = "",
    ) -> str:
        intent_name = str(intent.get("intent", "recommend_recipe"))
        if intent_name == "inventory_query":
            if not ingredients:
                return "Tủ lạnh hiện chưa có nguyên liệu nào được lưu."
            return (
                "Trong tủ lạnh hiện có: **"
                + ", ".join(ingredients)
                + "**. Mình đang dùng trạng thái đã lưu trong Memory."
            )

        prefix = ""
        if intent_name == "cooked_previous":
            if recorded_recipe:
                prefix = (
                    f"Mình đã ghi nhận bạn vừa nấu **{recorded_recipe}** và sẽ "
                    "không đề xuất lại món này.\n\n"
                )
            else:
                prefix = "Mình chưa tìm thấy món được đề xuất trước đó để ghi nhận.\n\n"

        if intent_name == "set_preference":
            preferences = intent.get("preferences", {}) or {
                intent.get("preference_key", ""): intent.get("preference_value", "")
            }
            summary = ", ".join(
                f"{key}: {value}" for key, value in preferences.items() if key and value
            )
            return f"Đã lưu sở thích **{summary}** vào Memory dài hạn."

        if not recipes:
            if ingredients:
                return prefix + (
                    "Mình đã nhớ nguyên liệu **"
                    + ", ".join(ingredients)
                    + "** nhưng chưa tìm được công thức phù hợp trong cơ sở dữ liệu."
                )
            return prefix + (
                "Mình chưa có đủ nguyên liệu. Hãy nhập nguyên liệu hoặc gửi ảnh tủ lạnh."
            )

        if self.reasoner.available:
            try:
                generated = self.reasoner.generate_text(
                    f"""Bạn là Response Generator của FridgeChef AI.
Trả lời tiếng Việt, ngắn gọn, dùng Markdown, không bịa dữ liệu.
Yêu cầu: {goal}
Nguyên liệu đang có: {ingredients}
Sở thích: {context.get('preferences', {})}
Món đã nấu: {context.get('history', [])}
Công thức đã được Recommendation Agent chọn: {recipes}
Dinh dưỡng: {nutrition}
Trình bày tối đa 3 recipe card gồm tên món, nguyên liệu cần thêm, cách làm và lưu ý."""
                )
                if generated:
                    return prefix + generated
            except Exception:
                pass

        lines = [prefix.rstrip(), "### Gợi ý phù hợp nhất"]
        for index, recipe in enumerate(recipes, 1):
            excerpt = " ".join(str(recipe.get("text", "")).split())[:650]
            lines.extend(
                [
                    f"\n#### {index}. {recipe.get('title', 'Món ăn')}",
                    excerpt,
                ]
            )
        notes = nutrition.get("assessment", [])
        if notes:
            lines.extend(["", "**Lưu ý dinh dưỡng:** " + " ".join(notes)])
        return "\n".join(line for line in lines if line is not None)
