from __future__ import annotations

import json
import shutil
from pathlib import Path
import pytest

from fridgechef_agent.database import Database
from fridgechef_agent.session_manager import session_manager
from fridgechef_agent.bootstrap import build_session_orchestrator
from fridgechef_agent.tools import RecipeValidationTool

def test_session_db_isolation(tmp_path, monkeypatch):
    # Set custom sessions directory for testing
    test_sessions_dir = tmp_path / "sessions"
    monkeypatch.setattr(session_manager, "sessions_dir", test_sessions_dir)
    
    # Define a clean test template path
    test_template_path = tmp_path / "template.db"
    monkeypatch.setattr("fridgechef_agent.session_manager.TEMPLATE_DB_PATH", test_template_path)
    
    # Initialize session_manager with clean test folders
    session_manager.sessions_dir.mkdir(parents=True, exist_ok=True)
    session_manager.init_template_db()
    
    # Create Session A
    session_a = session_manager.create_session(user_id="user-1", session_id="session_a")
    assert session_manager.validate_session_id(session_a)
    
    # Create Session B
    session_b = session_manager.create_session(user_id="user-1", session_id="session_b")
    assert session_manager.validate_session_id(session_b)
    
    # Verify separate database files exist
    assert (test_sessions_dir / "session_a" / "session.db").exists()
    assert (test_sessions_dir / "session_b" / "session.db").exists()
    
    # Query database in Session A, add message
    db_a = session_manager.get_session_db(session_a)
    db_a.execute("INSERT INTO conversation_history(session_id, user_id, role, content) VALUES (?,?,?,?)", (session_a, "user-1", "user", "Tin nhắn từ A"))
    
    # Query database in Session B, check conversation history is empty
    db_b = session_manager.get_session_db(session_b)
    history_b = db_b.query("SELECT * FROM conversation_history")
    assert len(history_b) == 0
    
    # Check Session A history has 1 message
    history_a = db_a.query("SELECT * FROM conversation_history")
    assert len(history_a) == 1
    assert history_a[0]["content"] == "Tin nhắn từ A"


def test_recipe_validation_tool():
    tool = RecipeValidationTool()
    
    # Test valid recipe
    res = tool.run(
        session_id="test_sess",
        recipes=[{"title": "Trứng sốt cà chua", "text": "Xào trứng và cà chua."}],
        preferences={"avoid": "thịt bò"}
    )
    assert res["valid"] is True
    assert len(res["errors"]) == 0
    
    # Test invalid recipe (contains avoided ingredient)
    res_invalid = tool.run(
        session_id="test_sess",
        recipes=[{"title": "Bò né", "text": "Thịt bò nướng bản gang."}],
        preferences={"avoid": "thịt bò"}
    )
    assert res_invalid["valid"] is False
    assert len(res_invalid["errors"]) == 1
    assert "chứa nguyên liệu cần tránh" in res_invalid["errors"][0]
