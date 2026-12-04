"""The backend can serve the built dashboard. Off unless GT_FRONTEND_DIR is set."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from goldterm.app import create_app
from goldterm.config import DEFAULT_ORIGINS, ConfigError, Settings


@pytest.fixture
def ui(tmp_path):
    folder = tmp_path / "ui"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html><title>dashboard-marker</title>")
    (folder / "assets" / "app.js").write_text("console.log('asset-marker')")
    (tmp_path / "secret.txt").write_text("outside-the-folder")
    return folder


def make_client(tmp_path, frontend_dir):
    settings = Settings(database_url="sqlite:///%s" % (tmp_path / "t.db"), frontend_dir=frontend_dir)
    return TestClient(create_app(settings))


def test_the_dashboard_is_served_and_the_api_still_wins(tmp_path, ui):
    with make_client(tmp_path, ui) as client:
        page = client.get("/")
        assert page.status_code == 200 and "dashboard-marker" in page.text
        assert "asset-marker" in client.get("/assets/app.js").text
        health = client.get("/api/health")
        assert health.status_code == 200 and health.json()["status"] == "ok"
        assert client.get("/openapi.json").status_code == 200
        with client.websocket_connect("/ws/activity", headers={"origin": "http://127.0.0.1:8000"}) as ws:
            assert ws.receive_json()["kind"] == "hello"


def test_an_unknown_api_path_is_a_404_not_the_dashboard(tmp_path, ui):
    with make_client(tmp_path, ui) as client:
        reply = client.get("/api/nothing-here")
        assert reply.status_code == 404 and "dashboard-marker" not in reply.text


def test_nothing_is_served_by_default(tmp_path):
    with make_client(tmp_path, None) as client:
        assert client.get("/").status_code == 404
        assert client.get("/api/health").status_code == 200


@pytest.mark.parametrize("path", ["/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt",
                                  "/assets/../../secret.txt", "/assets/%2e%2e/%2e%2e/secret.txt"])
def test_files_outside_the_folder_are_not_served(tmp_path, ui, path):
    with make_client(tmp_path, ui) as client:
        assert "outside-the-folder" not in client.get(path).text


def test_the_folder_must_hold_an_index_page(tmp_path):
    with pytest.raises(ConfigError, match="GT_FRONTEND_DIR"):
        Settings(frontend_dir=tmp_path / "missing")
    (tmp_path / "empty").mkdir()
    with pytest.raises(ConfigError, match="index.html"):
        Settings(frontend_dir=tmp_path / "empty")


def test_the_folder_comes_from_the_environment_as_an_absolute_path(tmp_path, ui, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = Settings.from_env({"GT_FRONTEND_DIR": "ui"})
    assert settings.frontend_dir == ui.resolve()
    assert Settings.from_env({"GT_FRONTEND_DIR": "  "}).frontend_dir is None


def test_only_known_local_dashboard_origins_are_allowed_by_default(tmp_path):
    assert set(DEFAULT_ORIGINS) == {"http://localhost:5173", "http://127.0.0.1:5173",
                                    "http://localhost:8000", "http://127.0.0.1:8000"}
    with make_client(tmp_path, None) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/activity", headers={"origin": "http://127.0.0.1:9999"}):
                pass
