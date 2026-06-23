from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field


@dataclass
class GoalAnalysis:
    intent: str = "recommend_recipe"
    ingredients: list[str] = field(default_factory=list)
    ingredient_items: list[dict[str, object]] = field(default_factory=list)
    preference_key: str = ""
    preference_value: str = ""
    preferences: dict[str, str] = field(default_factory=dict)
    refers_to_previous_recipe: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _split_ingredients(value: str) -> list[str]:
    value = re.split(
        r"[.?!]|\b(?:hãy|giúp|gợi ý|tư vấn|thì|để|nhé)\b",
        value,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    parts = re.split(r"\s*(?:,|;|/|\bvà\b|\bcùng\b)\s*", value, flags=re.IGNORECASE)
    ingredients: list[str] = []
    for part in parts:
        cleaned = re.sub(
            r"^\s*(?:\d+(?:[.,]\d+)?\s*)?"
            r"(?:kg|g|gram|quả|trái|bó|miếng|con|hộp|gói)?\s*",
            "",
            part,
            flags=re.IGNORECASE,
        ).strip(" -:")
        if cleaned and 1 <= len(cleaned.split()) <= 7:
            if cleaned.casefold() not in {item.casefold() for item in ingredients}:
                ingredients.append(cleaned)
    return ingredients


def extract_inventory_items(text: str) -> list[dict[str, object]]:
    normalized = " ".join(text.strip().split())
    captured = ""
    for pattern in (
        r"(?:tôi|mình|em|chúng tôi)\s+(?:đang\s+)?có\s+(.+)",
        r"nguyên liệu\s+(?:gồm|là)\s*[:\-]?\s*(.+)",
        r"nguyên liệu\s*[:\-]\s*(.+)",
    ):
        match = re.search(pattern, normalized, re.IGNORECASE)
        if match:
            captured = re.split(
                r"[.?!]|\b(?:hãy|giúp|gợi ý|tư vấn|để|nhé)\b",
                match.group(1),
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
            break
    if not captured:
        return []

    items: list[dict[str, object]] = []
    for raw in re.split(r"\s*(?:,|;|/|\bvà\b|\bcùng\b)\s*", captured, flags=re.IGNORECASE):
        part = raw.strip(" -:")
        if not part:
            continue
        prefix = re.match(
            r"^(?P<quantity>\d+(?:[.,]\d+)?)\s*"
            r"(?P<unit>kg|g|gram|quả|trái|cây|bó|miếng|con|hộp|gói|ml|lít)?\s*"
            r"(?P<name>.+)$",
            part,
            re.IGNORECASE,
        )
        suffix = re.match(
            r"^(?P<name>.+?)\s*[x×]\s*(?P<quantity>\d+(?:[.,]\d+)?)"
            r"(?:\s*(?P<unit>kg|g|quả|trái|cây|bó|miếng|con|hộp|gói|ml|lít))?$",
            part,
            re.IGNORECASE,
        )
        match = suffix or prefix
        if match:
            name = match.group("name").strip()
            quantity = float(match.group("quantity").replace(",", "."))
            unit = (match.groupdict().get("unit") or "").strip()
        else:
            name, quantity, unit = part, 1.0, ""
        if name and 1 <= len(name.split()) <= 7:
            items.append({"name": name, "quantity": quantity, "unit": unit})
    return items


def extract_ingredients(text: str) -> list[str]:
    normalized = " ".join(text.strip().split())
    patterns = (
        r"(?:tôi|mình|em|chúng tôi)\s+(?:đang\s+)?có\s+(.+)",
        r"thêm\s+(.+?)(?:\s+nữa)?(?:[.?!]|$)",
        r"nguyên liệu\s+(?:gồm|là)\s*[:\-]?\s*(.+)",
        r"nguyên liệu\s*[:\-]\s*(.+)",
        r"(?:nấu|làm|gợi ý)[^.?!]*?\s(?:từ|với)\s+(.+)",
    )
    for pattern in patterns:
        match = re.search(pattern, normalized, re.IGNORECASE)
        if match:
            return _split_ingredients(match.group(1))
    return []


def analyze_goal(text: str) -> GoalAnalysis:
    lowered = " ".join(text.casefold().split())
    ingredients = extract_ingredients(text)
    ingredient_items = extract_inventory_items(text)
    if ingredient_items:
        ingredients = [str(item["name"]) for item in ingredient_items]

    if any(
        phrase in lowered
        for phrase in (
            "trong tủ lạnh tôi còn gì",
            "tủ lạnh còn gì",
            "còn nguyên liệu gì",
            "nguyên liệu đang có",
            "kiểm tra tồn kho",
        )
    ):
        return GoalAnalysis(intent="inventory_query")

    if any(
        phrase in lowered
        for phrase in (
            "vừa nấu món đó",
            "đã nấu món đó",
            "vừa làm món đó",
            "tôi nấu rồi",
            "món đó rồi",
        )
    ):
        return GoalAnalysis(
            intent="cooked_previous",
            refers_to_previous_recipe=True,
        )

    dislike = re.search(
        r"(?:không ăn|không thích|dị ứng)\s+([^,.!?]+)", text, re.IGNORECASE
    )
    like = re.search(
        r"(?:tôi|mình|em)?\s*thích\s+(.+?)(?:\s+và\s+không|\s+nhưng|[,.!?]|$)",
        text,
        re.IGNORECASE,
    )
    preferences: dict[str, str] = {}
    if like:
        preferences["like"] = like.group(1).strip()
    if dislike:
        preferences["avoid"] = dislike.group(1).strip()
    if preferences:
        first_key = next(iter(preferences))
        return GoalAnalysis(
            intent="set_preference",
            preference_key=first_key,
            preference_value=preferences[first_key],
            preferences=preferences,
        )

    if ingredients:
        return GoalAnalysis(
            intent="add_ingredients",
            ingredients=ingredients,
            ingredient_items=ingredient_items,
        )

    return GoalAnalysis(intent="recommend_recipe")
