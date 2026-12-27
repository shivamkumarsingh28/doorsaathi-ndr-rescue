from core.config import get_settings


def test_ops_and_brand_settings_read_environment(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("OPS_PASSWORD", "test-only")
    monkeypatch.setenv("BRANDS_DIR", str(tmp_path))

    settings = get_settings()

    assert settings.ops_password == "test-only"
    assert settings.brands_dir == str(tmp_path)
