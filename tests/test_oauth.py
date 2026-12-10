import json
import time
from app import main


def test_oauth_state_is_saved_and_validated(tmp_path, monkeypatch):
    path = tmp_path / "oauth-state.json"
    monkeypatch.setattr(main.settings, "youtube_oauth_state_file", str(path))
    main._store_oauth_state("state-123", "verifier-456")
    saved = main._valid_oauth_state("state-123")
    assert saved["code_verifier"] == "verifier-456"
    assert main._valid_oauth_state("wrong-state") is None


def test_expired_oauth_state_is_rejected_and_deleted(tmp_path, monkeypatch):
    path = tmp_path / "oauth-state.json"
    monkeypatch.setattr(main.settings, "youtube_oauth_state_file", str(path))
    main._store_oauth_state("state-123")
    saved = json.loads(path.read_text())
    saved["created_at"] = time.time() - 901
    path.write_text(json.dumps(saved))
    assert main._valid_oauth_state("state-123") is None
    assert not path.exists()
