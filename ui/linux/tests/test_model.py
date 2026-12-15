from freefall_ui.disclosure import Consent, company, first_run, indicator, recipients
from freefall_ui.geometry import Cue, Display, Rect, buffer_size, flight_point, input_region, place_cue
from freefall_ui.layer_shell import premultiply_argb
from freefall_ui.model import ImageZoom, MotionClock, SessionModel
from freefall_ui.shell import choose_shell, desktop_kind, shell_reason
from freefall_ui.theme import contrast_ratio, palette


def test_contrast_of_text_and_buttons():
    for dark in (False, True):
        colors = palette(dark)
        assert contrast_ratio(colors["ink"], colors["surface"]) >= 7
        assert contrast_ratio(colors["ink2"], colors["surface"]) >= 4.5
        assert contrast_ratio(colors["on_button"], colors["button"]) >= 4.5
        assert contrast_ratio(colors["focus"], colors["surface"]) >= 3


def test_disclosure_matches_macos_intent():
    assert company("openai") == "OpenAI"
    assert recipients("Demo") == []
    assert "on this computer only" in first_run([])
    names = recipients("OpenRouter", "google/gemini-3.1-flash-lite", openai_key=True)
    assert names[0].startswith("OpenRouter")
    assert "Google" in names[0]
    assert "OpenAI" in names
    text = first_run(names)
    assert "OpenRouter" in text and "while it is running" in text
    consent = Consent()
    assert not consent.covers(names)
    consent.accept(names)
    assert consent.covers(names)
    assert "Private mode" in indicator("app", "", names)
    assert "Kate" in indicator("app", "Kate", [], active=False)


def test_cue_placement_global_local_and_scale():
    screens = [
        Display("DP-1", 0, 0, 1920, 1080, 1),
        Display("DP-2", 1920, 0, 1920, 1080, 2),
    ]
    placed = place_cue(screens, Cue("DP-2", 2000, 100, "page", "point"))
    assert placed[0].name == "DP-2"
    assert placed[1:] == (80, 100)
    local = place_cue(screens, Cue("DP-2", 40, 50))
    assert local[1:] == (40, 50)
    indexed = place_cue(screens, Cue("1", 10, 10))
    assert indexed[0].name == "DP-1"
    second_index = place_cue(screens, Cue("2", 10, 10))
    assert second_index[0].name == "DP-2"
    assert second_index[1:] == (10, 10)
    assert buffer_size(1920, 1080, 2) == (3840, 2160)
    assert input_region(800, 600, None) == []
    pill = Rect(10, 10, 40, 20)
    assert input_region(800, 600, pill) == [pill]
    assert input_region(30, 30, Rect(20, 20, 40, 40)) == [Rect(20, 20, 10, 10)]
    start = flight_point((0, 0), (100, 0), 0)
    end = flight_point((0, 0), (100, 0), 1)
    mid = flight_point((0, 0), (100, 0), 0.5)
    assert start == (0, 0)
    assert abs(end[0] - 100) < 1e-6 and abs(end[1]) < 1e-6
    assert mid[1] < 0  # the arc lifts


def test_shell_choice_documents_gnome_fallback():
    assert desktop_kind({"XDG_CURRENT_DESKTOP": "KDE", "WAYLAND_DISPLAY": "wayland-0"}) == "kde"
    assert desktop_kind({"XDG_CURRENT_DESKTOP": "GNOME", "WAYLAND_DISPLAY": "wayland-0"}) == "gnome"
    assert desktop_kind({"XDG_CURRENT_DESKTOP": "Hyprland", "WAYLAND_DISPLAY": "wayland-1"}) == "wlroots"
    assert choose_shell("kde", True) == "wlr-layer-shell"
    assert choose_shell("gnome", True) == "always-on-top"
    assert choose_shell("kde", False) == "always-on-top"
    assert choose_shell("x11", True) == "always-on-top"
    assert "GNOME" in shell_reason("gnome", "always-on-top")
    assert "wlr-layer-shell" in shell_reason("kde", "wlr-layer-shell")


def test_premultiply():
    raw = bytearray([10, 20, 30, 128, 1, 2, 3, 255])
    out = premultiply_argb(raw, 2, 1, 8)
    assert out[0] == 10 * 128 // 255
    assert out[4:8] == bytearray([1, 2, 3, 255])


def test_session_events_confirm_hover_and_double_esc():
    model = SessionModel()
    model.on_event("state", {"state": "listening"}, 0)
    assert model.state == "listening"
    assert "Listening" in model.toast_visible(0)
    model.on_event("transcript", {"text": "scr", "final": False}, 0)
    model.on_event("transcript", {"text": "scroll down", "final": True}, 1)
    assert model.transcript[-1].text == "scroll down"
    assert model.transcript[-1].final
    model.on_event("pointer.cue", {"display": "DP-1", "x": 10, "y": 20, "kind": "click"}, 1)
    assert model.cue.x == 10
    model.on_event("ink", {"shape": "clear", "params": {}}, 1)
    model.on_event("ink", {"shape": "rect", "params": {"x": 1, "y": 2, "w": 3, "h": 4}, "ttl_ms": 1000}, 1)
    assert model.ink[-1].shape == "rect"
    model.on_event("confirm.request", {"confirm_id": "c1", "text": "send it", "risk": 0.9}, 0)
    assert model.confirm.risk == "high"
    assert abs(model.confirm.remaining(1) - 7) < 0.01
    model.hover(True, 1)
    assert abs(model.confirm.remaining(4) - 7) < 0.01
    model.hover(False, 4)
    assert model.tick_confirm(4) is None
    assert model.tick_confirm(20) == "c1"
    assert model.note_escape(10) is False
    assert model.note_escape(10.4) is True
    model.on_event("error", {"code": "x", "message": "bad sk-supersecretvalue"}, 0)
    assert "sk-" not in model.error
    model.on_event("task", {"task_id": 7, "state": "active", "title": "Open Kate", "notes": "one"}, 0)
    assert model.active_task().task_id == "7"
    assert model.active_task().notes == ["one"]


def test_image_zoom_and_motion_pause():
    zoom = ImageZoom()
    zoom.click_image("mark")
    assert zoom.open and zoom.token == "mark"
    zoom.click_image("mark")
    assert not zoom.open
    zoom.click_image("mark")
    zoom.click_away()
    assert not zoom.open
    clock = MotionClock()
    clock.advance(0.5)
    clock.paused = True
    clock.advance(2)
    assert clock.t == 0.5
    clock.paused = False
    clock.reduce = True
    clock.advance(2)
    assert clock.t == 0.5


def test_layer_shell_opcodes():
    from freefall_ui.wlr_layer_shell import ZwlrLayerShellV1, ZwlrLayerSurfaceV1

    assert [message.name for message in ZwlrLayerShellV1.requests] == ["get_layer_surface", "destroy"]
    surface = [message.name for message in ZwlrLayerSurfaceV1.requests]
    assert surface[:8] == [
        "set_size",
        "set_anchor",
        "set_exclusive_zone",
        "set_margin",
        "set_keyboard_interactivity",
        "get_popup",
        "ack_configure",
        "destroy",
    ]
    assert [message.name for message in ZwlrLayerSurfaceV1.events] == ["configure", "closed"]
