from __future__ import annotations

import json
from pathlib import Path

import pytest

from fridgechef_agent.database import Database
from fridgechef_agent.cooking import CookingSessionManager
from fridgechef_agent.memory import MemoryManager
from fridgechef_agent.orchestrator import AgentOrchestrator
from fridgechef_agent.planner import Planner
from fridgechef_agent.reflection import ReflectionEngine
from fridgechef_agent.tools import (
    AgentTool,
    InventoryTool,
    MealPlannerTool,
    MemoryTool,
    NutritionAnalyzerTool,
    PreferenceTool,
    RecipeHistoryTool,
    RecipeSearchTool,
    RefrigeratorMemoryTool,
    ToolRegistry,
    UserHistoryTool,
)


class FakeReasoner:
    available = False

    def generate_json(self, prompt):
        raise AssertionError("Không được gọi trong test offline.")

    def generate_text(self, prompt):
        raise AssertionError("Không được gọi trong test offline.")


class FakeDetector(AgentTool):
    name = "ingredient_detector"
    description = "Fake detector"

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def run(self, **kwargs):
        output = self.outputs[min(self.calls, len(self.outputs) - 1)]
        self.calls += 1
        return {"ingredients": output}


@pytest.fixture()
def agent(tmp_path):
    index = tmp_path / "book_index.json"
    index.write_text(
        json.dumps(
            {
                "source": "Sách kiểm thử",
                "recipes": [
                    {
                        "title": "TRỨNG SỐT CÀ CHUA",
                        "text": "Nguyên liệu trứng cà chua. Đánh trứng, xào cà chua rồi đảo đều.",
                    },
                    {
                        "title": "CANH CÀ CHUA",
                        "text": "Cà chua, hành, nước dùng. Nấu sôi và nêm vừa ăn.",
                    },
                    {
                        "title": "TRỨNG CHIÊN XÚC XÍCH",
                        "text": "Trứng, xúc xích, hành. Chiên trứng với xúc xích.",
                    },
                    {
                        "title": "XÚC XÍCH XÀO TRỨNG",
                        "text": "Xúc xích, trứng và rau. Xào nhanh trên lửa vừa.",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    db = Database(tmp_path / "test.db")
    memory = MemoryManager(db)
    registry = ToolRegistry()
    detector = FakeDetector([["trứng", "cà chua"]])
    for tool in (
        detector,
        RecipeSearchTool(index),
        NutritionAnalyzerTool(),
        MemoryTool(memory),
        InventoryTool(memory),
        RecipeHistoryTool(memory),
        UserHistoryTool(memory),
        RefrigeratorMemoryTool(memory),
        PreferenceTool(memory),
        MealPlannerTool(),
    ):
        registry.register(tool)
    orchestrator = AgentOrchestrator(
        Planner(FakeReasoner(), registry),
        registry,
        memory,
        ReflectionEngine(),
        FakeReasoner(),
        max_replans=1,
    )
    return orchestrator, detector


def test_plan_execute_reflect_and_tool_calling(agent, tmp_path):
    orchestrator, detector = agent
    image = tmp_path / "image.jpg"
    image.write_bytes(b"fake")
    result = orchestrator.run("Gợi ý món ăn", "u1", image_path=str(image))
    assert result["status"] == "completed"
    assert detector.calls == 1
    assert "recipe_search" in result["tool_results"]
    assert any(item["phase"] == "plan" for item in result["trace"])
    assert any(item["phase"] == "reflect" for item in result["trace"])


def test_long_term_memory_supports_multi_turn(agent, tmp_path):
    orchestrator, _ = agent
    image = tmp_path / "image.jpg"
    image.write_bytes(b"fake")
    first = orchestrator.run("Nhận diện và gợi ý món", "u2", image_path=str(image))
    second = orchestrator.run(
        "Dùng lại nguyên liệu vừa nhận diện để gợi ý tiếp",
        "u2",
        session_id=first["session_id"],
    )
    assert second["ingredients"] == ["trứng", "cà chua"]
    assert len(orchestrator.memory.conversation(first["session_id"])) == 4


def test_reflection_replans_when_first_detection_is_empty(tmp_path):
    index = tmp_path / "book_index.json"
    index.write_text(
        json.dumps(
            {
                "source": "Sách kiểm thử",
                "recipes": [{"title": "MÓN TRỨNG", "text": "trứng hành"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    memory = MemoryManager(Database(tmp_path / "test.db"))
    registry = ToolRegistry()
    detector = FakeDetector([[], ["trứng"]])
    for tool in (
        detector,
        RecipeSearchTool(index),
        NutritionAnalyzerTool(),
        UserHistoryTool(memory),
        RefrigeratorMemoryTool(memory),
        PreferenceTool(memory),
        MealPlannerTool(),
    ):
        registry.register(tool)
    orchestrator = AgentOrchestrator(
        Planner(FakeReasoner(), registry),
        registry,
        memory,
        ReflectionEngine(),
        FakeReasoner(),
        max_replans=1,
    )
    image = tmp_path / "image.jpg"
    image.write_bytes(b"fake")
    result = orchestrator.run("Gợi ý món", "u3", image_path=str(image))
    assert detector.calls == 2
    assert any(item["phase"] == "replan" for item in result["trace"])
    assert result["status"] == "completed"


def test_text_ingredients_complete_without_image(agent):
    orchestrator, detector = agent
    result = orchestrator.run(
        "Tôi có trứng và cà chua. Hãy gợi ý món ăn phù hợp.",
        "u4",
    )
    assert result["status"] == "completed"
    assert result["ingredients"] == ["trứng", "cà chua"]
    assert detector.calls == 0
    recipes = result["tool_results"]["recipe_search"]["recipes"]
    assert recipes
    assert recipes[0]["score"] > 0


def test_sqlite_recipe_database_is_seeded(tmp_path):
    index = tmp_path / "book_index.json"
    index.write_text(
        json.dumps(
            {
                "source": "Sách kiểm thử",
                "recipes": [
                    {"title": "TRỨNG SỐT CÀ CHUA", "text": "trứng cà chua"},
                    {"title": "CANH RAU", "text": "rau cải nước dùng"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    database = Database(tmp_path / "recipes.db")
    assert database.seed_recipes_from_index(index) == 2
    assert database.query("SELECT COUNT(*) AS count FROM recipes")[0]["count"] == 2
    tool = RecipeSearchTool(index, database)
    result = tool.run(ingredients=["trứng", "cà chua"])
    assert result["recipes"][0]["title"] == "TRỨNG SỐT CÀ CHUA"


def test_analyze_endpoint_passes_string_defaults(monkeypatch):
    import importlib.util
    from fastapi.testclient import TestClient

    source_root = Path(__file__).resolve().parents[1]
    module_path = source_root / "app" / "main.py"
    if not module_path.exists():
        module_path = source_root / "main.py"
    spec = importlib.util.spec_from_file_location("fridgechef_api_main", module_path)
    main = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(main)
    captured = {}

    def fake_run(goal, user_id, session_id=None, image_path=None):
        captured.update(
            goal=goal,
            user_id=user_id,
            session_id=session_id,
            image_path=image_path,
        )
        return {
            "status": "completed",
            "session_id": "test-session",
            "ingredients": ["cà chua"],
            "answer": "Món thử nghiệm",
            "tool_results": {
                "recipe_search": {
                    "sources": [{"title": "Món thử nghiệm", "score": 1.0}],
                    "source_book": "Sách kiểm thử",
                }
            },
            "trace": [],
        }

    monkeypatch.setattr(main.orchestrator, "run", fake_run)
    response = TestClient(main.app).post(
        "/api/analyze",
        files={"file": ("ingredients.png", b"fake-image", "image/png")},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert captured["user_id"] == "demo-user"
    assert isinstance(captured["goal"], str)
    assert captured["image_path"]


def test_required_three_turn_memory_flow(agent):
    orchestrator, _ = agent
    first = orchestrator.run("Tôi có trứng và xúc xích", "memory-user")
    assert first["status"] == "completed"
    assert first["recipes"]
    first_title = first["recipes"][0]["title"]

    second = orchestrator.run(
        "Tôi vừa nấu món đó rồi",
        "memory-user",
        session_id=first["session_id"],
    )
    assert first_title in second["answer"]
    assert all(recipe["title"] != first_title for recipe in second["recipes"])

    third = orchestrator.run(
        "Trong tủ lạnh tôi còn gì?",
        "memory-user",
        session_id=first["session_id"],
    )
    assert third["status"] == "completed"
    assert set(third["ingredients"]) == {"trứng", "xúc xích"}
    assert "trứng" in third["answer"].lower()


def test_sessions_inventory_and_saved_recipe_are_persistent(agent):
    orchestrator, _ = agent
    result = orchestrator.run("Tôi có trứng và cà chua", "persistent-user")
    sessions = orchestrator.memory.list_sessions("persistent-user")
    assert sessions[0]["id"] == result["session_id"]
    assert len(orchestrator.memory.inventory("persistent-user")) == 2
    orchestrator.memory.save_recipe(
        "persistent-user", "TRỨNG SỐT CÀ CHUA", {"score": 0.9}
    )
    assert orchestrator.memory.saved_recipes("persistent-user")[0]["recipe_title"]


def test_multiple_preferences_are_saved_in_one_turn(agent):
    orchestrator, _ = agent
    result = orchestrator.run(
        "Tôi thích ăn cay và không ăn hải sản",
        "preference-user",
    )
    assert result["status"] == "completed"
    assert orchestrator.memory.preferences("preference-user") == {
        "like": "ăn cay",
        "avoid": "hải sản",
    }


def test_cooking_session_persists_progress_and_resumes(tmp_path):
    database = Database(tmp_path / "cooking.db")
    cooking = CookingSessionManager(database)
    created = cooking.create(
        "cook-user",
        {
            "title": "TRỨNG CHIÊN XÚC XÍCH",
            "text": "Trứng, xúc xích và hành lá.",
        },
        chat_session_id="chat-1",
    )
    assert created["status"] == "active"
    assert created["current_step"] == 1
    assert created["total_steps"] == 6

    after_step = cooking.complete_step(created["id"], 1)
    assert after_step["current_step"] == 2
    assert after_step["completed_steps"] == 1

    reloaded = CookingSessionManager(Database(tmp_path / "cooking.db"))
    active = reloaded.active("cook-user")
    assert active["id"] == created["id"]
    assert active["current_step"] == 2
    assert active["steps"][0]["status"] == "completed"

    paused = reloaded.pause(created["id"])
    assert paused["status"] == "paused"
    resumed = reloaded.resume(created["id"])
    assert resumed["status"] == "active"
    assert resumed["current_step"] == 2


def test_cooking_session_enforces_order_restart_and_completion(tmp_path):
    database = Database(tmp_path / "cooking.db")
    cooking = CookingSessionManager(database)
    created = cooking.create(
        "cook-user",
        {"title": "TRỨNG SỐT CÀ CHUA", "text": "Trứng và cà chua."},
    )
    with pytest.raises(ValueError, match="đúng thứ tự"):
        cooking.complete_step(created["id"], 3)

    cooking.complete_step(created["id"], 1)
    restarted = cooking.resume(created["id"], restart=True)
    assert restarted["current_step"] == 1
    assert restarted["completed_steps"] == 0

    for step in range(1, restarted["total_steps"] + 1):
        completed = cooking.complete_step(created["id"], step)
    assert completed["status"] == "completed"
    assert completed["progress_percent"] == 100
    assert cooking.active("cook-user") == {}
    history = database.query(
        "SELECT recipe_title,action FROM recipe_history WHERE user_id=?",
        ("cook-user",),
    )
    assert history == [{"recipe_title": "TRỨNG SỐT CÀ CHUA", "action": "cooked"}]


def test_completed_recipe_consumes_session_inventory_and_logs_usage(tmp_path):
    database = Database(tmp_path / "inventory-consumption.db")
    memory = MemoryManager(database)
    memory.ensure_session("chat-consume", "inventory-user")
    memory.add_ingredients(
        "inventory-user",
        ["Trứng", "Xúc xích", "Cà chua"],
        session_id="chat-consume",
        ingredient_items=[
            {"name": "Trứng", "quantity": 2, "unit": "quả"},
            {"name": "Xúc xích", "quantity": 2, "unit": "cây"},
            {"name": "Cà chua", "quantity": 1, "unit": "quả"},
        ],
    )
    cooking_session = memory.cooking.create(
        "inventory-user",
        {"title": "TRỨNG CHIÊN XÚC XÍCH"},
        chat_session_id="chat-consume",
    )

    for step_number in range(1, cooking_session["total_steps"] + 1):
        completed = memory.cooking.complete_step(
            cooking_session["id"], step_number
        )

    assert completed["status"] == "completed"
    inventory = memory.inventory("inventory-user", "chat-consume")
    assert [(item["ingredient"], item["quantity"]) for item in inventory] == [
        ("Cà chua", 1.0)
    ]
    usage = database.query(
        """SELECT ingredient,quantity_used,quantity_before,quantity_after
           FROM ingredient_usage_log
           WHERE recipe_session_id=? ORDER BY ingredient""",
        (cooking_session["id"],),
    )
    assert usage == [
        {
            "ingredient": "Trứng",
            "quantity_used": 2.0,
            "quantity_before": 2.0,
            "quantity_after": 0.0,
        },
        {
            "ingredient": "Xúc xích",
            "quantity_used": 2.0,
            "quantity_before": 2.0,
            "quantity_after": 0.0,
        },
    ]
    assert database.query(
        "SELECT COUNT(*) AS count FROM recipe_history WHERE user_id=?",
        ("inventory-user",),
    )[0]["count"] == 1

    memory.cooking.complete_step(
        cooking_session["id"], cooking_session["total_steps"]
    )
    assert database.query(
        """SELECT COUNT(*) AS count FROM ingredient_usage_log
           WHERE recipe_session_id=?""",
        (cooking_session["id"],),
    )[0]["count"] == 2


def test_new_session_clears_session_memory_but_keeps_long_term_memory(tmp_path):
    database = Database(tmp_path / "session-isolation.db")
    memory = MemoryManager(database)
    memory.ensure_session("session-a", "session-user")
    memory.add_message("session-a", "session-user", "user", "Tôi có trứng")
    memory.add_ingredients(
        "session-user",
        ["Trứng", "Xúc xích"],
        session_id="session-a",
        ingredient_items=[
            {"name": "Trứng", "quantity": 2, "unit": "quả"},
            {"name": "Xúc xích", "quantity": 2, "unit": "cây"},
        ],
    )
    memory.set_preference("session-user", "like", "ăn cay")
    memory.set_long_term("session-user", "allergies", ["đậu phộng"])
    memory.save_recipe("session-user", "TRỨNG CHIÊN XÚC XÍCH")
    memory.record_recipe("session-user", "completed-recipe", "MÓN ĐÃ NẤU")

    session_b = memory.start_new_session("session-user")
    assert session_b != "session-a"
    assert memory.inventory("session-user", session_b) == []
    assert memory.conversation(session_b) == []

    memory.add_ingredients(
        "session-user",
        ["Thịt bò", "Hành"],
        session_id=session_b,
        ingredient_items=[
            {"name": "Thịt bò", "quantity": 1, "unit": "kg"},
            {"name": "Hành", "quantity": 1, "unit": "bó"},
        ],
    )
    assert {
        item["ingredient"] for item in memory.inventory("session-user", session_b)
    } == {"Thịt bò", "Hành"}
    assert memory.inventory("session-user", "session-a") == []
    assert memory.preferences("session-user") == {"like": "ăn cay"}
    assert memory.get_long_term("session-user", "allergies") == ["đậu phộng"]
    assert memory.saved_recipes("session-user")[0]["recipe_title"] == (
        "TRỨNG CHIÊN XÚC XÍCH"
    )
    assert memory.cooking_history("session-user")[0]["dish_name"] == "MÓN ĐÃ NẤU"


def test_cooking_api_create_complete_and_resume(monkeypatch, tmp_path):
    import importlib.util
    from fastapi.testclient import TestClient

    source_root = Path(__file__).resolve().parents[1]
    module_path = source_root / "app" / "main.py"
    if not module_path.exists():
        module_path = source_root / "main.py"
    spec = importlib.util.spec_from_file_location("fridgechef_cooking_api", module_path)
    main = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(main)
    test_sessions_dir = tmp_path / "sessions"
    test_sessions_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main.session_manager, "sessions_dir", test_sessions_dir)
    
    test_template_path = tmp_path / "template.db"
    monkeypatch.setattr("fridgechef_agent.session_manager.TEMPLATE_DB_PATH", test_template_path)
    main.session_manager.init_template_db()

    cooking = CookingSessionManager(Database(tmp_path / "api-cooking.db"))
    monkeypatch.setattr(main.orchestrator.memory, "cooking", cooking)
    client = TestClient(main.app)

    created_response = client.post(
        "/api/cooking/sessions",
        json={
            "user_id": "api-user",
            "chat_session_id": "chat-api",
            "recipe_title": "TRỨNG CHIÊN XÚC XÍCH",
            "recipe": {"title": "TRỨNG CHIÊN XÚC XÍCH"},
        },
    )
    assert created_response.status_code == 200
    created = created_response.json()["cooking_session"]

    step_response = client.post(
        f"/api/cooking/sessions/{created['id']}/steps/1/complete"
    )
    assert step_response.status_code == 200
    assert step_response.json()["cooking_session"]["current_step"] == 2

    pause_response = client.post(f"/api/cooking/sessions/{created['id']}/pause")
    assert pause_response.json()["cooking_session"]["status"] == "paused"
    active_response = client.get(
        "/api/cooking/sessions/active", params={"user_id": "api-user"}
    )
    assert active_response.json()["cooking_session"]["current_step"] == 2

    restart_response = client.post(
        f"/api/cooking/sessions/{created['id']}/resume",
        json={"action": "restart"},
    )
    restarted = restart_response.json()["cooking_session"]
    assert restarted["status"] == "active"
    assert restarted["current_step"] == 1
    assert restarted["completed_steps"] == 0


def test_scroll_layout_has_single_panel_scroll_contract():
    source_root = Path(__file__).resolve().parents[1]
    css_path = source_root / "app" / "static" / "style.css"
    if not css_path.exists():
        css_path = source_root / "static" / "style.css"
    css = css_path.read_text(encoding="utf-8")
    assert "grid-template-rows: auto minmax(0, 1fr) auto" in css
    assert ".messages {" in css and "overflow-y: auto" in css
    assert ".side-list {" in css and "min-height: 0" in css
    assert ".memory-panel {" in css and "overflow-y: auto" in css
    assert "height: 100dvh" in css
