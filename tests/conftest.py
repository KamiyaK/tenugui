import pytest


@pytest.fixture(autouse=True)
def _ui_settings_in_tmp(tmp_path_factory, monkeypatch):
    """テストが、使っている人の UI の設定を読んだり書き換えたりしないようにする。"""
    monkeypatch.setenv("TENUGUI_UI_SETTINGS", str(tmp_path_factory.mktemp("ui") / "ui.json"))
