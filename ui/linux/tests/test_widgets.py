import os

from PySide6.QtWidgets import QApplication

from freefall_ui.model import SessionModel
from freefall_ui.onboarding import Onboarding
from freefall_ui.popover import Popover
from freefall_ui.settings import SettingsWindow
from freefall_ui.widgets import PrimaryButton, drop_pixmap


def test_windows_expose_accessible_names(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _app = QApplication.instance() or QApplication([])
    model = SessionModel()
    model.on_event("task", {"task_id": "1", "state": "active", "title": "Scroll", "notes": ["down"]}, 0)
    popover = Popover(model)
    names = []
    from PySide6.QtWidgets import QWidget

    for widget in popover.findChildren(QWidget):
        if widget.accessibleName():
            names.append(widget.accessibleName())
    assert "Ask Freefall to do something" in names
    assert "Settings" in names
    assert "Talk" in names
    onboard = Onboarding(model)
    onboard.refresh()
    onboard.refresh()
    title = onboard.title.accessibleName()
    assert title == "Let Freefall hear you"
    assert onboard.art.height() == 168
    settings = SettingsWindow(model)
    assert settings.accessibleName() == "Freefall Settings"
    button = PrimaryButton("Allow")
    assert button.accessibleName() == "Allow"
    image = drop_pixmap("listening", 32)
    assert not image.isNull()
    assert image.width() == 32
