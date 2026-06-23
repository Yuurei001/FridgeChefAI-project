from __future__ import annotations

import uuid
from typing import Any

from .intent import analyze_goal, extract_ingredients
from .models import Plan
from .recommendation import RecommendationAgent
from .response_generator import ResponseGenerator


def extract_ingredients_from_goal(goal: str) -> list[str]:
    return extract_ingredients(goal)


class AgentOrchestrator:
    def __init__(
        self,
        planner,
        registry,
        memory,
        reflection,
        reasoner,
        max_steps: int = 10,
        max_replans: int = 2,
        recommendation_agent: RecommendationAgent | None = None,
        response_generator: ResponseGenerator | None = None,
    ):
        self.planner = planner
        self.registry = registry
        self.memory = memory
        self.reflection = reflection
        self.reasoner = reasoner
        self.max_steps = max_steps
        self.max_replans = max_replans
        self.recommendation_agent = recommendation_agent or RecommendationAgent()
        self.response_generator = response_generator or ResponseGenerator(reasoner)

    def run(
        self,
        goal: str,
        user_id: str,
        session_id: str | None = None,
        image_path: str | None = None,
        image_paths: list[str] | None = None,
    ) -> dict[str, Any]:
        session_id = session_id or uuid.uuid4().hex
        paths = list(image_paths or [])
        if image_path and image_path not in paths:
            paths.append(image_path)

        analysis = analyze_goal(goal)
        self.memory.add_message(session_id, user_id, "user", goal)
        context = self.memory.context(user_id, session_id)
        context["intent"] = analysis.to_dict()
        trace: list[dict[str, Any]] = [
            {"phase": "goal", "content": goal},
            {"phase": "intent", "content": analysis.to_dict()},
            {
                "phase": "memory",
                "summary": {
                    "inventory_count": len(context.get("inventory", [])),
                    "history_count": len(context.get("history", [])),
                    "conversation_turns": len(context.get("conversation", [])),
                },
            },
        ]
        all_results: dict[str, dict[str, Any]] = {}
        if analysis.ingredients:
            all_results["text_input"] = {
                "ok": True,
                "ingredients": analysis.ingredients,
            }

        plan: Plan | None = None
        final_reflection = None
        for replan_count in range(self.max_replans + 1):
            feedback = final_reflection.reason if final_reflection else ""
            plan = self.planner.create_plan(
                goal,
                context,
                bool(paths),
                version=replan_count + 1,
                feedback=feedback,
            )
            self.memory.save_plan(session_id, user_id, plan)
            trace.append({"phase": "plan", "content": plan.to_dict()})

            for task in plan.tasks[: self.max_steps]:
                arguments = self._resolve_arguments(
                    task.tool,
                    task.arguments,
                    user_id,
                    session_id,
                    paths,
                    goal,
                    analysis.to_dict(),
                    context,
                    all_results,
                )
                task.status = "running"
                result = self.registry.execute(task.tool, **arguments)
                task.status = "completed" if result.get("ok") else "failed"
                task.result = result
                all_results[task.tool] = result
                self.memory.save_task(session_id, plan.version, task)
                self.memory.save_execution(session_id, task.tool, arguments, result)
                trace.append(
                    {
                        "phase": "tool",
                        "task": task.id,
                        "tool": task.tool,
                        "ok": result.get("ok", True),
                        "summary": self._result_summary(result),
                    }
                )
                detected = result.get("ingredients", [])
                if task.tool == "ingredient_detector" and detected:
                    self.memory.remember_ingredients(session_id, user_id, detected)

            final_reflection = self.reflection.evaluate(
                goal,
                all_results,
                replan_count,
                self.max_replans,
                intent=analysis.intent,
            )
            self.memory.save_reflection(session_id, plan.version, final_reflection)
            trace.append({"phase": "reflect", "content": final_reflection.to_dict()})
            if final_reflection.complete or not final_reflection.needs_replan:
                break
            context = self.memory.context(user_id, session_id)
            context["intent"] = analysis.to_dict()
            trace.append({"phase": "replan", "reason": final_reflection.reason})

        context = self.memory.context(user_id, session_id)
        ingredients = self._current_ingredients(all_results, context)
        
        # Check fallback response first
        fallback_reply = all_results.get("fallback_response_tool", {}).get("reply", "")
        
        retrieved = all_results.get("recipe_generator_tool", {}).get("recipes", [])
        if not retrieved:
            retrieved = all_results.get("recipe_search", {}).get("recipes", [])
            
        recipes = self.recommendation_agent.select(retrieved, context)
        if recipes:
            self.memory.set_last_recommendations(
                user_id, [str(recipe.get("title", "")) for recipe in recipes]
            )
        recorded = all_results.get("recipe_history", {}).get("recorded_recipe", "")
        
        if fallback_reply:
            answer = fallback_reply
        elif not ingredients and analysis.intent == "recommend_recipe":
            answer = "Hiện tại mình chưa có danh sách nguyên liệu trong phiên này. Bạn có thể upload ảnh tủ lạnh hoặc nhập nguyên liệu thủ công, mình sẽ phân tích rồi gợi ý món phù hợp."
        else:
            answer = self.response_generator.generate(
                goal,
                analysis.to_dict(),
                context,
                ingredients,
                recipes,
                all_results.get("nutrition_analyzer", {}),
                recorded_recipe=recorded,
            )
            
        self.memory.add_message(session_id, user_id, "assistant", answer)
        
        # Write to session chat history file
        from .session_manager import session_manager
        session_manager.save_chat_history(session_id, self.memory.conversation(session_id, 100))
        
        return {
            "status": (
                "completed"
                if final_reflection and final_reflection.complete
                else "needs_input"
            ),
            "session_id": session_id,
            "goal": goal,
            "intent": analysis.to_dict(),
            "plan": plan.to_dict() if plan else {},
            "ingredients": ingredients,
            "recipes": recipes,
            "answer": answer,
            "tool_results": all_results,
            "reflection": final_reflection.to_dict() if final_reflection else {},
            "trace": trace,
            "memory": self.memory.memory_summary(user_id, session_id),
        }

    def _resolve_arguments(
        self,
        tool: str,
        planned: dict[str, Any],
        user_id: str,
        session_id: str,
        image_paths: list[str],
        goal: str,
        intent: dict[str, Any],
        context: dict[str, Any],
        results: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        import time
        args = dict(planned)
        args.update(user_id=user_id, session_id=session_id)
        if tool in {"ingredient_detector", "detect_ingredients_tool"}:
            args["image_paths"] = image_paths

        ingredients = self._current_ingredients(results, context)
        if intent.get("ingredients"):
            ingredients = list(intent["ingredients"])
            
        if tool in {"recipe_search", "recipe_generator_tool", "nutrition_analyzer"}:
            args["ingredients"] = ingredients
            
        if tool == "recipe_search":
            cooked = [
                str(item.get("dish_name", ""))
                for item in context.get("history", [])
                if item.get("dish_name")
            ]
            if intent.get("intent") == "cooked_previous":
                previous = self.memory.last_recipe(user_id)
                if previous:
                    cooked.append(previous)
            args["exclude_titles"] = cooked
            args["query"] = " ".join(ingredients) if ingredients else goal
            args["k"] = 8
            
        if tool == "recipe_generator_tool":
            args["query"] = " ".join(ingredients) if ingredients else goal
            args["preferences"] = context.get("preferences", {})
            args["history"] = context.get("history", [])
            
        if tool == "recipe_validation_tool":
            args["recipes"] = results.get("recipe_generator_tool", {}).get("recipes", [])
            args["preferences"] = context.get("preferences", {})
            
        if tool == "memory_writer_tool":
            args["role"] = "user"
            args["content"] = goal
            args["state"] = {
                "intent": intent,
                "goal": goal,
                "timestamp": time.time()
            }
            
        if tool == "fallback_response_tool":
            args["goal"] = goal
            
        return args

    @staticmethod
    def _current_ingredients(
        results: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ) -> list[str]:
        candidates = results.get("detect_ingredients_tool", {}).get("ingredients", [])
        if not candidates:
            candidates = results.get("ingredient_detector", {}).get("ingredients", [])
        if not candidates:
            candidates = results.get("ingredient_memory_tool", {}).get("ingredients", [])
        if not candidates:
            candidates = results.get("text_input", {}).get("ingredients", [])
        inventory = results.get("inventory", {}).get("inventory", [])
        if not candidates and inventory:
            candidates = [str(item.get("ingredient", "")) for item in inventory]
        if not candidates:
            candidates = [
                str(item.get("ingredient", "")) for item in context.get("inventory", [])
            ]
        if not candidates:
            candidates = results.get("refrigerator_memory", {}).get(
                "last_detected_ingredients", []
            )
        return [item for item in candidates if item]

    @staticmethod
    def _result_summary(result: dict[str, Any]) -> dict[str, Any]:
        summary: dict[str, Any] = {}
        for key in (
            "ingredients",
            "changed",
            "recorded_recipe",
            "needs_input",
            "source_book",
            "assessment",
            "error",
        ):
            if key in result:
                summary[key] = result[key]
        if "inventory" in result:
            summary["inventory_count"] = len(result["inventory"])
        if "recipes" in result:
            summary["recipe_titles"] = [
                recipe.get("title") for recipe in result["recipes"]
            ]
        return summary
