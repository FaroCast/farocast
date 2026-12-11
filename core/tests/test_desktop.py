"""The desktop launcher: menu entry and icons go in and come out again, and nothing else is touched."""
import importlib.util
import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]


def launcher():
    spec = importlib.util.spec_from_file_location("farocast_launcher", REPO / "desktop" / "launcher.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the menu entry is the Linux launcher")
def test_install_and_uninstall_menu_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    mod = launcher()
    mod.install()
    entry = (tmp_path / "applications" / "farocast.desktop").read_text()
    assert 'desktop' in entry.split("Exec=")[1].splitlines()[0]
    assert "StartupWMClass=farocast-desktop" in entry
    assert len(list(tmp_path.glob("icons/hicolor/*/apps/farocast.png"))) == 5
    mod.uninstall()
    assert not (tmp_path / "applications" / "farocast.desktop").exists()
    assert not list(tmp_path.glob("icons/hicolor/*/apps/farocast.png"))


def test_window_keeps_to_the_local_address():
    main = (REPO / "desktop" / "main.js").read_text()
    assert "contextIsolation: true" in main and "nodeIntegration: false" in main
    assert "will-navigate" in main and "setWindowOpenHandler" in main
