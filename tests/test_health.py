from fastapi.testclient import TestClient

from api.routes import api


def test_health_ok() -> None:
    # WHY: /api/health is the deploy liveness probe; keep it behind the mount path.
    response = TestClient(api).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_main_mounts_api() -> None:
    # WHY: proves Streamlit owns / and the JSON API is mounted at /api in one process.
    import main

    assert str(main.app.script_path).endswith("ui" + "\\app.py".replace("\\", __import__("os").sep)) or str(
        main.app.script_path
    ).endswith("ui/app.py")
    assert any(str(r.path).startswith("/api") for r in main.app._user_routes)
