from __future__ import annotations

from pathlib import Path

from .database import Database
from .llm import GeminiReasoner
from .memory import MemoryManager
from .orchestrator import AgentOrchestrator
from .planner import Planner
from .reflection import ReflectionEngine
from .settings import Settings, settings
from .tools import (
    IngredientDetectorTool,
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


def build_orchestrator(config: Settings = settings) -> AgentOrchestrator:
    database = Database(config.database_path)
    index_path = Path(__file__).resolve().parents[1] / "data" / "book_index.json"
    database.seed_recipes_from_index(index_path)
    database.seed_builtin_recipes()
    memory = MemoryManager(database)
    reasoner = GeminiReasoner(
        config.gemini_api_key, config.gemini_model, enabled=config.llm_enabled
    )
    registry = ToolRegistry()
    for tool in (
        IngredientDetectorTool(reasoner),
        RecipeSearchTool(index_path, database),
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
    return AgentOrchestrator(
        planner=Planner(reasoner, registry),
        registry=registry,
        memory=memory,
        reflection=ReflectionEngine(),
        reasoner=reasoner,
        max_steps=config.max_agent_steps,
        max_replans=config.max_replans,
    )


def build_session_orchestrator(session_id: str, user_id: str = "demo-user", config: Settings = settings) -> AgentOrchestrator:
    from .session_manager import session_manager
    session_manager.create_session(user_id, session_id)
    db_path = session_manager.get_session_db_path(session_id)
    
    database = Database(db_path)
    memory = MemoryManager(database)
    
    reasoner = GeminiReasoner(
        config.gemini_api_key, config.gemini_model, enabled=config.llm_enabled
    )
    
    from .tools import (
        IngredientDetectorTool,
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
        # New Agentic tools:
        DetectIngredientsTool,
        IngredientMemoryTool,
        RecipeGeneratorTool,
        RecipeValidationTool,
        MemoryWriterTool,
        MemoryReaderTool,
        FallbackResponseTool
    )
    
    index_path = Path(__file__).resolve().parents[1] / "data" / "book_index.json"
    search_tool = RecipeSearchTool(index_path, database)
    
    registry = ToolRegistry()
    for tool in (
        IngredientDetectorTool(reasoner),
        search_tool,
        NutritionAnalyzerTool(),
        MemoryTool(memory),
        InventoryTool(memory),
        RecipeHistoryTool(memory),
        UserHistoryTool(memory),
        RefrigeratorMemoryTool(memory),
        PreferenceTool(memory),
        MealPlannerTool(),
        # New Agentic tools:
        DetectIngredientsTool(reasoner, memory),
        IngredientMemoryTool(memory),
        RecipeGeneratorTool(search_tool, reasoner),
        RecipeValidationTool(),
        MemoryWriterTool(memory),
        MemoryReaderTool(memory),
        FallbackResponseTool(reasoner)
    ):
        registry.register(tool)
        
    return AgentOrchestrator(
        planner=Planner(reasoner, registry),
        registry=registry,
        memory=memory,
        reflection=ReflectionEngine(),
        reasoner=reasoner,
        max_steps=config.max_agent_steps,
        max_replans=config.max_replans,
    )

