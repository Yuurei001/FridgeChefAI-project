from __future__ import annotations

from typing import Any


class RecommendationAgent:
    """Ranks retrieved recipes using memory instead of asking the LLM to decide."""

    def select(
        self,
        recipes: list[dict[str, Any]],
        context: dict[str, Any],
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        cooked = {
            str(item.get("dish_name", "")).casefold()
            for item in context.get("history", [])
        }
        preferences = " ".join(context.get("preferences", {}).values()).casefold()
        ranked: list[tuple[float, dict[str, Any]]] = []
        for recipe in recipes:
            title = str(recipe.get("title", ""))
            text = f"{title} {recipe.get('text', '')}".casefold()
            if title.casefold() in cooked:
                continue
            score = float(recipe.get("score", 0))
            if preferences and any(word in text for word in preferences.split()):
                score += 0.15
            ranked.append((score, recipe))
        ranked.sort(key=lambda item: item[0], reverse=True)
        return [recipe for _, recipe in ranked[:limit]]
