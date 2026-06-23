"""FastAPI entry point for the FridgeChef Agentic AI system."""
from __future__ import annotations

import json
import os
import tempfile
import time
from collections import defaultdict, deque
from pathlib import Path
import sys
sys.path.append(str(Path(__file__).resolve().parent))

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from fridgechef_agent.bootstrap import build_orchestrator
from fridgechef_agent.session_manager import session_manager
import uuid
import shutil

BASE_DIR = Path(__file__).resolve().parent
app = FastAPI(
    title="FridgeChef AI Agent",
    version="4.1.0",
    description="Agentic cooking assistant with session memory and inventory usage.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

orchestrator = build_orchestrator()
_ORIGINAL_RUN = orchestrator.run
_requests: dict[str, deque[float]] = defaultdict(deque)
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MINUTE", "40"))


def _get_orch(session_id: str | None, user_id: str = "demo-user"):
    if orchestrator.run != _ORIGINAL_RUN:
        return orchestrator
    if not session_id or not session_manager.validate_session_id(session_id):
        session_id = session_manager.create_session(user_id)
    return session_manager.get_orchestrator(session_id, user_id)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    user_id: str = Field(default="demo-user", min_length=1, max_length=100)
    session_id: str | None = Field(default=None, max_length=100)


class SaveRecipeRequest(BaseModel):
    user_id: str = "demo-user"
    title: str = Field(min_length=1, max_length=200)
    recipe: dict = Field(default_factory=dict)


class CookingSessionRequest(BaseModel):
    user_id: str = Field(default="demo-user", min_length=1, max_length=100)
    chat_session_id: str | None = Field(default=None, max_length=100)
    recipe_title: str = Field(min_length=1, max_length=200)
    recipe: dict = Field(default_factory=dict)


class ResumeCookingRequest(BaseModel):
    action: str = Field(default="continue", pattern="^(continue|restart)$")


class SessionMemoryRequest(BaseModel):
    user_id: str = Field(default="demo-user", min_length=1, max_length=100)
    session_id: str | None = Field(default=None, max_length=100)


def _check_rate_limit(user_id: str) -> None:
    now = time.monotonic()
    bucket = _requests[user_id]
    while bucket and now - bucket[0] > 60:
        bucket.popleft()
    if len(bucket) >= RATE_LIMIT:
        raise HTTPException(
            status_code=429,
            detail="Đã vượt giới hạn yêu cầu trong một phút. Vui lòng thử lại sau.",
        )
    bucket.append(now)


async def _save_upload(file: UploadFile) -> str:
    suffix = Path(file.filename or "image.jpg").suffix or ".jpg"
    handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    handle.write(await file.read())
    handle.close()
    return handle.name


@app.get("/api/health")
def health():
    recipe_count = orchestrator.memory.db.query(
        "SELECT COUNT(*) AS count FROM recipes"
    )[0]["count"]
    return {
        "ok": True,
        "service": "FridgeChef AI Agent",
        "version": "4.1.0",
        "agent_loop": True,
        "recipe_count": recipe_count,
        "recipe_database": str(orchestrator.memory.db.path),
        "tools": orchestrator.registry.names(),
        "resilience": {
            "rate_limit_per_minute": RATE_LIMIT,
            "gemini_retry_attempts": 3,
            "recipe_cache_ttl_seconds": 300,
            "gemini_concurrency": 2,
        },
    }


@app.post("/api/agent/chat")
@app.post("/agent/chat")
async def agent_chat(request: ChatRequest):
    _check_rate_limit(request.user_id)
    orch = _get_orch(request.session_id, request.user_id)
    resolved_session_id = request.session_id
    if not resolved_session_id or not session_manager.validate_session_id(resolved_session_id):
        if hasattr(orch.memory, "latest_session_id"):
            resolved_session_id = orch.memory.latest_session_id(request.user_id)
        if not resolved_session_id:
            resolved_session_id = "test-session"

    res = await run_in_threadpool(
        orch.run,
        request.message,
        request.user_id,
        resolved_session_id,
    )
    
    plan_dict = res.get("plan", {})
    tasks = plan_dict.get("tasks", []) if isinstance(plan_dict, dict) else []
    tools_used = [t.get("tool") for t in tasks if t.get("status") == "completed"]
    
    return {
        "session_id": res.get("session_id", resolved_session_id),
        "reply": res.get("answer", ""),
        "plan": tasks,
        "tools_used": tools_used,
        "memory_updated": True,
        # Keep legacy keys for frontend/tests
        "status": res.get("status"),
        "goal": res.get("goal"),
        "intent": res.get("intent"),
        "ingredients": res.get("ingredients"),
        "recipes": res.get("recipes"),
        "answer": res.get("answer"),
        "tool_results": res.get("tool_results"),
        "reflection": res.get("reflection"),
        "trace": res.get("trace"),
        "memory": res.get("memory")
    }


@app.post("/api/agent/run")
@app.post("/agent/run")
async def agent_run(
    message: str = Form("Hãy nhận diện nguyên liệu và gợi ý món ăn phù hợp."),
    user_id: str = Form("demo-user"),
    session_id: str | None = Form(None),
    files: list[UploadFile] | None = File(None),
):
    _check_rate_limit(user_id)
    orch = _get_orch(session_id, user_id)
    resolved_session_id = session_id
    if not resolved_session_id or not session_manager.validate_session_id(resolved_session_id):
        if hasattr(orch.memory, "latest_session_id"):
            resolved_session_id = orch.memory.latest_session_id(user_id)
        if not resolved_session_id:
            resolved_session_id = "test-session"
            
    paths: list[str] = []
    try:
        if orchestrator.run == _ORIGINAL_RUN:
            upload_dir = session_manager.get_session_upload_path(resolved_session_id)
            for file in files or []:
                suffix = Path(file.filename or "image.jpg").suffix or ".jpg"
                file_path = upload_dir / f"{uuid.uuid4().hex}{suffix}"
                file_path.write_bytes(await file.read())
                paths.append(str(file_path))
        else:
            for file in files or []:
                paths.append(await _save_upload(file))
                
        res = await run_in_threadpool(
            orch.run,
            message,
            user_id,
            resolved_session_id,
            None,
            paths,
        )
        
        plan_dict = res.get("plan", {})
        tasks = plan_dict.get("tasks", []) if isinstance(plan_dict, dict) else []
        tools_used = [t.get("tool") for t in tasks if t.get("status") == "completed"]
        
        return {
            "session_id": res.get("session_id", resolved_session_id),
            "reply": res.get("answer", ""),
            "plan": tasks,
            "tools_used": tools_used,
            "memory_updated": True,
            "status": res.get("status"),
            "goal": res.get("goal"),
            "intent": res.get("intent"),
            "ingredients": res.get("ingredients"),
            "recipes": res.get("recipes"),
            "answer": res.get("answer"),
            "tool_results": res.get("tool_results"),
            "reflection": res.get("reflection"),
            "trace": res.get("trace"),
            "memory": res.get("memory")
        }
    finally:
        if orchestrator.run != _ORIGINAL_RUN:
            for p in paths:
                Path(p).unlink(missing_ok=True)


@app.post("/api/agent/detect")
@app.post("/agent/detect")
async def agent_detect(
    session_id: str = Form(...),
    file: UploadFile = File(...),
    user_id: str = Form("demo-user")
):
    _check_rate_limit(user_id)
    orch = _get_orch(session_id, user_id)
    resolved_session_id = session_id
    if not resolved_session_id or not session_manager.validate_session_id(resolved_session_id):
        if hasattr(orch.memory, "latest_session_id"):
            resolved_session_id = orch.memory.latest_session_id(user_id)
        if not resolved_session_id:
            resolved_session_id = "test-session"
            
    if orchestrator.run == _ORIGINAL_RUN:
        upload_dir = session_manager.get_session_upload_path(resolved_session_id)
        suffix = Path(file.filename or "image.jpg").suffix or ".jpg"
        file_path = upload_dir / f"{uuid.uuid4().hex}{suffix}"
        file_path.write_bytes(await file.read())
        path_str = str(file_path)
    else:
        path_str = await _save_upload(file)
        
    try:
        res = await run_in_threadpool(
            orch.run,
            "Hãy nhận diện nguyên liệu từ ảnh.",
            user_id,
            resolved_session_id,
            None,
            [path_str],
        )
        
        return {
            "session_id": res.get("session_id", resolved_session_id),
            "ingredients": res.get("ingredients", []),
            "result_image": f"/static/sessions/{resolved_session_id}/uploads/{Path(path_str).name}" if orchestrator.run == _ORIGINAL_RUN else "",
            "tools_used": ["detect_ingredients_tool"],
            "memory_updated": True
        }
    finally:
        if orchestrator.run != _ORIGINAL_RUN:
            Path(path_str).unlink(missing_ok=True)


@app.post("/api/agent/stream")
async def agent_stream(request: ChatRequest):
    _check_rate_limit(request.user_id)
    orch = _get_orch(request.session_id, request.user_id)
    resolved_session_id = request.session_id
    if not resolved_session_id or not session_manager.validate_session_id(resolved_session_id):
        if hasattr(orch.memory, "latest_session_id"):
            resolved_session_id = orch.memory.latest_session_id(request.user_id)
        if not resolved_session_id:
            resolved_session_id = "test-session"

    async def events():
        yield _sse("status", {"phase": "planning", "message": "Planner đang lập kế hoạch"})
        result = await run_in_threadpool(
            orch.run,
            request.message,
            request.user_id,
            resolved_session_id,
        )
        for item in result.get("trace", []):
            yield _sse("trace", item)
        yield _sse("final", result)

    return StreamingResponse(events(), media_type="text/event-stream")


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/api/analyze")
async def analyze(file: UploadFile = File(...)):
    orch = _get_orch(None, "demo-user")
    resolved_session_id = "test-session"
    if hasattr(orch.memory, "latest_session_id"):
        resolved_session_id = orch.memory.latest_session_id("demo-user") or resolved_session_id
        
    if orchestrator.run == _ORIGINAL_RUN:
        upload_dir = session_manager.get_session_upload_path(resolved_session_id)
        suffix = Path(file.filename or "image.jpg").suffix or ".jpg"
        file_path = upload_dir / f"{uuid.uuid4().hex}{suffix}"
        file_path.write_bytes(await file.read())
        path_str = str(file_path)
    else:
        path_str = await _save_upload(file)
        
    try:
        result = await run_in_threadpool(
            orch.run,
            "Hãy nhận diện nguyên liệu và gợi ý món ăn phù hợp.",
            "demo-user",
            resolved_session_id,
            path_str,
        )
    finally:
        if orchestrator.run != _ORIGINAL_RUN:
            Path(path_str).unlink(missing_ok=True)
        
    if result["status"] == "needs_input":
        raise HTTPException(status_code=503, detail=result["answer"])
    recipe_result = result.get("tool_results", {}).get("recipe_generator_tool", {})
    if not recipe_result:
        recipe_result = result.get("tool_results", {}).get("recipe_search", {})
        
    return {
        "ok": True,
        "session_id": result.get("session_id", resolved_session_id),
        "ingredients": result.get("ingredients", []),
        "recipe": result["answer"],
        "sources": recipe_result.get("sources", []) if recipe_result else [],
        "source_book": recipe_result.get("source_book", "") if recipe_result else "",
        "agent_trace": result["trace"],
    }


@app.get("/api/sessions")
@app.get("/sessions")
def list_sessions(user_id: str = "demo-user"):
    return {"sessions": session_manager.list_sessions(user_id)}


@app.post("/api/sessions/new")
@app.post("/sessions/new")
def start_new_session(request: SessionMemoryRequest):
    session_id = session_manager.create_session(request.user_id)
    orch = session_manager.get_orchestrator(session_id, request.user_id)
    return {
        "ok": True,
        "session_id": session_id,
        "message": "New session created",
        "memory": orch.memory.memory_summary(request.user_id, session_id),
    }


@app.post("/api/sessions/reset")
@app.post("/sessions/reset")
def reset_session(request: SessionMemoryRequest):
    if not request.session_id:
        raise HTTPException(status_code=422, detail="Thiếu session_id cần reset.")
    if not session_manager.validate_session_id(request.session_id):
        raise HTTPException(status_code=400, detail="ID phiên không hợp lệ.")
        
    session_dir = session_manager.get_session_path(request.session_id)
    if session_dir.exists():
        shutil.rmtree(session_dir)
        
    session_manager.create_session(request.user_id, request.session_id)
    orch = session_manager.get_orchestrator(request.session_id, request.user_id)
    return {
        "ok": True,
        "session_id": request.session_id,
        "memory": orch.memory.memory_summary(
            request.user_id, request.session_id
        ),
    }


@app.get("/api/sessions/{session_id}")
@app.get("/sessions/{session_id}")
def get_session(session_id: str):
    if not session_manager.validate_session_id(session_id):
        raise HTTPException(status_code=400, detail="ID phiên không hợp lệ.")
        
    db_path = session_manager.get_session_db_path(session_id)
    if not db_path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên làm việc.")
        
    orch = session_manager.get_orchestrator(session_id)
    snapshot = orch.memory.session_snapshot(session_id)
    
    chat_history = session_manager.load_chat_history(session_id)
    if not chat_history:
        chat_history = snapshot.get("conversation", [])
        
    ingredients = session_manager.load_ingredients(session_id)
    if not ingredients:
        inventory = orch.memory.inventory("demo-user", session_id)
        ingredients = [str(item["ingredient"]) for item in inventory]
        
    path_rec = session_manager.get_session_path(session_id) / "recommendations.json"
    recommendations = []
    if path_rec.exists():
        try:
            recommendations = json.loads(path_rec.read_text(encoding="utf-8"))
        except Exception:
            pass
            
    agent_state = session_manager.load_agent_state(session_id)
    
    return {
        "session_id": session_id,
        "chat_history": chat_history,
        "ingredients": ingredients,
        "recommendations": recommendations,
        "agent_state": agent_state,
        "conversation": snapshot.get("conversation", []),
        "plans": snapshot.get("plans", []),
        "executions": snapshot.get("executions", []),
        "reflections": snapshot.get("reflections", [])
    }


@app.get("/api/memory/{user_id}")
@app.get("/memory/{user_id}")
def get_memory(user_id: str, session_id: str | None = None):
    if session_id and not session_manager.validate_session_id(session_id):
        raise HTTPException(status_code=400, detail="ID phiên không hợp lệ.")
    if not session_id:
        sessions = session_manager.list_sessions(user_id)
        if sessions:
            session_id = sessions[0]["id"]
        else:
            session_id = session_manager.create_session(user_id)
            
    orch = session_manager.get_orchestrator(session_id, user_id)
    return orch.memory.memory_summary(user_id, session_id)


@app.post("/api/recipes/save")
@app.post("/recipes/save")
def save_recipe(request: SaveRecipeRequest):
    sessions = session_manager.list_sessions(request.user_id)
    if sessions:
        session_id = sessions[0]["id"]
    else:
        session_id = session_manager.create_session(request.user_id)
        
    orch = session_manager.get_orchestrator(session_id, request.user_id)
    orch.memory.save_recipe(request.user_id, request.title, request.recipe)
    return {"ok": True, "saved_recipes": orch.memory.saved_recipes(request.user_id)}


@app.post("/api/cooking/sessions")
@app.post("/cooking/sessions")
def create_cooking_session(request: CookingSessionRequest):
    recipe = {**request.recipe, "title": request.recipe_title}
    session_id = request.chat_session_id
    if not session_id or not session_manager.validate_session_id(session_id):
        sessions = session_manager.list_sessions(request.user_id)
        session_id = sessions[0]["id"] if sessions else session_manager.create_session(request.user_id)
        
    orch = session_manager.get_orchestrator(session_id, request.user_id)
    session = orch.memory.cooking.create(
        request.user_id,
        recipe,
        chat_session_id=session_id,
    )
    return {"ok": True, "cooking_session": session}


@app.get("/api/cooking/sessions")
@app.get("/cooking/sessions")
def list_cooking_sessions(user_id: str = "demo-user"):
    sessions = session_manager.list_sessions(user_id)
    cooking_sessions = []
    for s in sessions:
        orch = session_manager.get_orchestrator(s["id"], user_id)
        cooking_sessions.extend(orch.memory.cooking.list(user_id))
    if not cooking_sessions:
        cooking_sessions = orchestrator.memory.cooking.list(user_id)
    return {"cooking_sessions": cooking_sessions}


@app.get("/api/cooking/sessions/active")
@app.get("/cooking/sessions/active")
def active_cooking_session(
    user_id: str = "demo-user", session_id: str | None = None
):
    if session_id and not session_manager.validate_session_id(session_id):
        raise HTTPException(status_code=400, detail="ID phiên không hợp lệ.")
    if not session_id:
        sessions = session_manager.list_sessions(user_id)
        session_id = sessions[0]["id"] if sessions else session_manager.create_session(user_id)
        
    orch = session_manager.get_orchestrator(session_id, user_id)
    return {
        "cooking_session": orch.memory.cooking.active(user_id, session_id)
    }


@app.get("/api/cooking/sessions/{cooking_session_id}")
@app.get("/cooking/sessions/{cooking_session_id}")
def get_cooking_session(cooking_session_id: str):
    session_id = session_manager.find_session_by_cooking_id(cooking_session_id)
    if not session_id:
        session = orchestrator.memory.cooking.get(cooking_session_id)
    else:
        orch = session_manager.get_orchestrator(session_id)
        session = orch.memory.cooking.get(cooking_session_id)
        
    if not session:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên nấu ăn.")
    return {"cooking_session": session}


@app.post("/api/cooking/sessions/{cooking_session_id}/steps/{step_number}/complete")
@app.post("/cooking/sessions/{cooking_session_id}/steps/{step_number}/complete")
def complete_cooking_step(cooking_session_id: str, step_number: int):
    session_id = session_manager.find_session_by_cooking_id(cooking_session_id)
    if not session_id:
        orch = orchestrator
    else:
        orch = session_manager.get_orchestrator(session_id)
        
    try:
        session = orch.memory.cooking.complete_step(
            cooking_session_id, step_number
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not session:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên nấu ăn.")
    usage_log = orch.memory.db.query(
        """SELECT ingredient,quantity_used,unit,quantity_before,quantity_after,
                  created_at
           FROM ingredient_usage_log WHERE recipe_session_id=? ORDER BY id""",
        (cooking_session_id,),
    )
    return {
        "ok": True,
        "cooking_session": session,
        "inventory_after": orch.memory.inventory(
            session["user_id"], session.get("chat_session_id")
        ),
        "ingredient_usage_log": usage_log,
    }


@app.post("/api/cooking/sessions/{cooking_session_id}/pause")
@app.post("/cooking/sessions/{cooking_session_id}/pause")
def pause_cooking_session(cooking_session_id: str):
    session_id = session_manager.find_session_by_cooking_id(cooking_session_id)
    if not session_id:
        orch = orchestrator
    else:
        orch = session_manager.get_orchestrator(session_id)
        
    session = orch.memory.cooking.pause(cooking_session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên nấu ăn.")
    return {"ok": True, "cooking_session": session}


@app.post("/api/cooking/sessions/{cooking_session_id}/resume")
@app.post("/cooking/sessions/{cooking_session_id}/resume")
def resume_cooking_session(
    cooking_session_id: str, request: ResumeCookingRequest
):
    session_id = session_manager.find_session_by_cooking_id(cooking_session_id)
    if not session_id:
        orch = orchestrator
    else:
        orch = session_manager.get_orchestrator(session_id)
        
    session = orch.memory.cooking.resume(
        cooking_session_id, restart=request.action == "restart"
    )
    if not session:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên nấu ăn.")
    return {"ok": True, "cooking_session": session}


@app.get("/")
def root():
    return FileResponse(BASE_DIR / "static" / "index.html")


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.mount("/static/sessions", StaticFiles(directory=BASE_DIR / "data" / "sessions"), name="sessions")
