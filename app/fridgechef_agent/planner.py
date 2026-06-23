from __future__ import annotations

from typing import Any

from .models import Plan, Task


class Planner:
    def __init__(self, reasoner, registry):
        self.reasoner = reasoner
        self.registry = registry

    def create_plan(
        self,
        goal: str,
        context: dict[str, Any],
        has_image: bool,
        version: int = 1,
        feedback: str = "",
    ) -> Plan:
        available = set(self.registry.names())
        
        # Check if we are using the new Agentic tools or the old ones
        if "memory_reader_tool" in available:
            # 1. Try LLM dynamic planning if reasoner is available
            if self.reasoner and self.reasoner.available:
                try:
                    context_summary = {
                        "conversation_length": len(context.get("conversation", [])),
                        "inventory_ingredients": [item.get("ingredient") for item in context.get("inventory", [])],
                        "preferences": context.get("preferences", {})
                    }
                    prompt = f"""Bạn là Planner Agent của FridgeChef AI.
Hãy phân tích yêu cầu của người dùng và trạng thái hiện tại để lập một kế hoạch gồm các bước sử dụng tool.

Các công cụ có sẵn:
1. `memory_reader_tool`: Đọc memory của session hiện tại (chat history, ingredients, preferences).
2. `detect_ingredients_tool`: Nhận diện nguyên liệu từ ảnh/video (nếu có ảnh).
3. `recipe_generator_tool`: Truy vấn công thức và gợi ý món ăn dựa trên nguyên liệu và sở thích.
4. `recipe_validation_tool`: Kiểm tra món ăn gợi ý có đáp ứng đúng yêu cầu của người dùng không.
5. `memory_writer_tool`: Lưu kết quả gợi ý, trạng thái agent và chat history mới vào session.
6. `fallback_response_tool`: Phản hồi thân thiện khi yêu cầu nằm ngoài phạm vi nấu ăn hoặc thiếu thông tin cần thiết.
7. `ingredient_memory_tool`: Đọc danh sách nguyên liệu đã detect trong session hiện tại.

Thông tin đầu vào:
- Tin nhắn của người dùng: "{goal}"
- Có đính kèm ảnh: {has_image}
- Ngữ cảnh session hiện tại: {context_summary}

Hãy chọn các bước phù hợp nhất để trả lời người dùng.
Trả về một JSON object duy nhất có cấu trúc sau:
{{
  "intent": "recommend_recipe | detect_ingredients | query_inventory | set_preference | out_of_scope",
  "goal": "{goal}",
  "rationale": "Lý giải ngắn gọn bằng tiếng Việt...",
  "tasks": [
    {{
      "tool": "tên_tool_ở_trên",
      "instruction": "Mô tả công việc chi tiết cho bước này..."
    }}
  ]
}}
Chỉ trả về JSON hợp lệ, không có markdown formatting.
"""
                    plan_json = self.reasoner.generate_json(prompt)
                    tasks: list[Task] = []
                    for idx, t in enumerate(plan_json.get("tasks", []), 1):
                        tool_name = t.get("tool")
                        if tool_name in available:
                            tasks.append(
                                Task(
                                    id=f"t{idx}",
                                    tool=tool_name,
                                    instruction=t.get("instruction", ""),
                                    arguments={}
                                )
                            )
                    if tasks:
                        return Plan(goal, tasks, plan_json.get("rationale", ""), version)
                except Exception as e:
                    print(f"[Planner] LLM Planning failed, falling back: {e}")

            # 2. Rule-based fallback for Agentic tools
            intent = context.get("intent", {})
            intent_name = str(intent.get("intent", "recommend_recipe"))
            tasks = []

            def add_new_task(tool: str, instruction: str, arguments: dict[str, Any] | None = None):
                if tool in available:
                    tasks.append(
                        Task(
                            id=f"t{len(tasks) + 1}",
                            tool=tool,
                            instruction=instruction,
                            arguments=arguments or {}
                        )
                    )

            add_new_task("memory_reader_tool", "Đọc bộ nhớ phiên hiện tại.")
            if has_image:
                add_new_task("detect_ingredients_tool", "Gọi AI nhận diện nguyên liệu từ ảnh.")
                add_new_task("recipe_generator_tool", "Gợi ý món ăn dựa trên nguyên liệu vừa nhận diện.")
                add_new_task("recipe_validation_tool", "Kiểm tra sự phù hợp của món ăn.")
                add_new_task("memory_writer_tool", "Lưu kết quả gợi ý vào bộ nhớ.")
            elif intent_name == "inventory_query":
                add_new_task("ingredient_memory_tool", "Đọc các nguyên liệu hiện có trong phiên.")
                add_new_task("memory_writer_tool", "Ghi nhận trạng thái truy vấn.")
            elif intent_name == "set_preference":
                add_new_task("memory_writer_tool", "Ghi nhận sở thích mới của người dùng.")
            elif intent_name == "out_of_scope":
                add_new_task("fallback_response_tool", "Trả lời hướng dẫn người dùng.")
            else:
                add_new_task("recipe_generator_tool", "Tìm và gợi ý món ăn dựa trên nguyên liệu hiện có.")
                add_new_task("recipe_validation_tool", "Xác thực chất lượng món ăn.")
                add_new_task("memory_writer_tool", "Lưu thông tin gợi ý mới.")

            rationale = f"Planner xác định ý định '{intent_name}' và lập kế hoạch sử dụng các tools Agentic mới."
            if feedback:
                rationale += f" Phản hồi vòng trước: {feedback}"
            return Plan(goal, tasks, rationale, version)
            
        else:
            # Deterministic policy keeps tool selection auditable for legacy tools
            intent = context.get("intent", {})
            intent_name = str(intent.get("intent", "recommend_recipe"))
            tasks = []

            def add(tool: str, instruction: str, arguments: dict[str, Any] | None = None):
                if tool in available:
                    tasks.append(
                        Task(
                            id=f"t{len(tasks) + 1}",
                            tool=tool,
                            instruction=instruction,
                            arguments=arguments or {},
                        )
                    )

            add("memory", "Đọc hội thoại và memory dài hạn trước khi hành động.")
            if has_image:
                add("ingredient_detector", "Nhận diện và hợp nhất nguyên liệu từ ảnh.")

            if intent_name == "inventory_query":
                add("inventory", "Đọc nguyên liệu hiện còn trong tủ lạnh.", {"action": "read"})
            elif intent_name == "set_preference":
                add(
                    "preference",
                    "Lưu sở thích hoặc thực phẩm cần tránh.",
                    {
                        "action": "set",
                        "key": intent.get("preference_key", ""),
                        "value": intent.get("preference_value", ""),
                        "preferences": intent.get("preferences", {}),
                    },
                )
            else:
                if intent.get("ingredients"):
                    add(
                        "inventory",
                        "Cập nhật các nguyên liệu người dùng vừa khai báo.",
                        {
                            "action": "add",
                            "ingredients": intent.get("ingredients", []),
                            "ingredient_items": intent.get("ingredient_items", []),
                        },
                    )
                else:
                    add("inventory", "Đọc tồn kho làm ngữ cảnh.", {"action": "read"})
                add("preference", "Đọc sở thích và thực phẩm cần tránh.")
                add("recipe_history", "Đọc lịch sử nấu để tránh lặp lại.", {"action": "read"})
                if intent_name == "cooked_previous":
                    add(
                        "recipe_history",
                        "Ghi nhận món vừa nấu từ đề xuất gần nhất.",
                        {"action": "record_previous"},
                    )
                add("recipe_search", "Truy hồi công thức phù hợp từ SQLite.")
                add("nutrition_analyzer", "Đánh giá cân bằng dinh dưỡng.")

            if not tasks:
                fallback = "refrigerator_memory" if "refrigerator_memory" in available else ""
                add(fallback, "Đọc trạng thái nguyên liệu.") if fallback else None
                add("recipe_search", "Tìm công thức phù hợp.")
                add("nutrition_analyzer", "Đánh giá dinh dưỡng.")

            rationale = (
                f"Planner xác định ý định '{intent_name}', đọc memory trước và chỉ gọi "
                "các tool cần thiết."
            )
            if feedback:
                rationale += f" Phản hồi vòng trước: {feedback}"
            return Plan(goal, tasks, rationale, version)
