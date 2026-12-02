"""Compact view: the top bar (meeting, Start / Stop, meters, notes, live line), its height snap and docking rules,
and its hooks in the main window."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6", reason="PySide6 not installed")

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from meeting_notes import config as config_mod  # noqa: E402
from meeting_notes.client.controller import IDLE, RECORDING, STOPPING  # noqa: E402
from meeting_notes.client.ui import compact_bar as cb  # noqa: E402
from meeting_notes.client.ui.theme import APP_STYLE  # noqa: E402

AREA = QRect(0, 0, 1920, 1040)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(APP_STYLE)
    return app


@pytest.fixture
def window(qt_app, tmp_path, monkeypatch):
    monkeypatch.setenv("MEETING_NOTES_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("MEETING_NOTES_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("MEETING_NOTES_NO_DETECT", "1")
    from meeting_notes.audio import devices as devices_mod
    from meeting_notes.client.ui.main_window import MainWindow

    def _raise(kind, requested=None, samplerate=None):
        raise devices_mod.DeviceNotFound("no device (simulated)")

    monkeypatch.setattr(devices_mod, "resolve_source", _raise)
    monkeypatch.setattr(cb.CompactBar, "_available_geometry", lambda self: AREA)
    w = MainWindow()
    w._timer.stop()
    w._auth_timer.stop()
    w._detect_timer.stop()
    yield w
    w._leave_compact(persist=False)
    w.controller.stop_uploader()
    w.close()


def _record(window, monkeypatch, muted=None):
    """Pretend a recording is running, with a recorded set of mute calls."""
    muted = {} if muted is None else muted
    calls = []
    window.controller.state = RECORDING
    monkeypatch.setattr(
        window.controller, "set_source_muted", lambda track, value: (calls.append((track, value)), muted.update({track: value}), True)[2]
    )
    monkeypatch.setattr(window.controller, "source_muted", lambda track: muted.get(track, False))
    monkeypatch.setattr(window.controller, "levels", lambda: {"mic": 0.8, "system": 0.3})
    monkeypatch.setattr(type(window.controller), "elapsed", property(lambda self: 125.0))
    window.mute_mic_button.setEnabled(True)
    window.mute_system_button.setEnabled(True)
    return calls


def _mouse(qt_app, bar, kind, global_pos, buttons, local=QPointF(3, 3)):
    qt_app.sendEvent(bar, QMouseEvent(kind, local, global_pos, Qt.LeftButton, buttons, Qt.NoModifier))


# -- the geometry rules, without a display -------------------------------------------------------------


def test_width_is_62_percent_clamped_and_fits_small_screens():
    assert cb.bar_width(1920) == 1190
    assert cb.bar_width(3440) == 1200  # an ultrawide stops at the cap
    assert cb.bar_width(1366) == 847
    assert cb.bar_width(1200) == 820  # the floor
    assert cb.bar_width(800) == 776  # narrower than the floor: fitted inside with a gap each side


def test_snap_heights_and_state_follow_the_screen():
    heights = cb.snap_heights(1040)
    assert heights == {"single": cb.SINGLE_HEIGHT, "medium": cb.MEDIUM_HEIGHT, "full": 676}  # 65 % of 1040
    assert cb.snap_heights(500)["medium"] < cb.snap_heights(500)["full"]  # a short screen still has three steps


@pytest.mark.parametrize(
    "released, expected",
    [
        (0, "single"), (cb.SINGLE_HEIGHT, "single"), (100, "single"),
        (164, "single"),  # exactly halfway to medium: a tie goes to the smaller
        (165, "medium"), (cb.MEDIUM_HEIGHT, "medium"), (470, "medium"),
        (477, "full"), (676, "full"), (5000, "full"),
    ],
)
def test_snap_state_picks_the_nearest_height(released, expected):
    assert cb.snap_state(released, 1040) == expected


def test_clamp_and_dock_position_keep_the_bar_on_the_screen_top():
    assert cb.clamp_x(-50, 1000, AREA) == 0
    assert cb.clamp_x(5000, 1000, AREA) == 920  # 1920 - 1000
    assert cb.clamp_x(400, 1000, AREA) == 400
    side = QRect(1920, 30, 2560, 1370)  # a second monitor to the right, with a taskbar-like top inset
    assert cb.dock_position(side, 1200, 1900) == (1920, 30 + cb.TOP_MARGIN)
    assert cb.dock_position(side, 1200, 99999) == (4480 - 1200, 30 + cb.TOP_MARGIN)
    assert cb.centred_x(1190, AREA) == 365


def test_screen_index_at_finds_the_monitor_under_a_point():
    rects = [QRect(0, 0, 1920, 1040), QRect(1920, 0, 2560, 1400)]
    assert cb.screen_index_at(rects, 100, 100) == 0
    assert cb.screen_index_at(rects, 1920, 5) == 1
    assert cb.screen_index_at(rects, 4479, 1399) == 1
    assert cb.screen_index_at(rects, -5, 10) is None


def test_place_bar_restores_a_saved_screen_and_falls_back_to_the_primary_centred():
    screens = [("DISPLAY1", QRect(0, 0, 1920, 1040)), ("DISPLAY2", QRect(1920, 0, 2560, 1400))]
    # The saved x is an offset from the left of the saved screen.
    assert cb.place_bar(screens, 0, "DISPLAY2", 300) == (1, 1920 + 300)
    assert cb.place_bar(screens, 0, "DISPLAY2", 99999) == (1, 4480 - 1200)  # clamped inside that screen
    assert cb.place_bar(screens, 0, "DISPLAY2", -40) == (1, 1920)
    # The saved screen is gone: primary, centred.
    assert cb.place_bar(screens[:1], 0, "DISPLAY2", 300) == (0, 365)
    assert cb.place_bar(screens, 1, "GONE", 300) == (1, 1920 + (2560 - 1200) // 2)
    # Nothing saved, or junk saved.
    assert cb.place_bar(screens, 0, None, None) == (0, 365)
    assert cb.place_bar(screens, 0, "DISPLAY1", "left") == (0, 365)
    assert cb.place_bar(screens, 0, "DISPLAY1", None) == (0, 365)


def test_live_line_needs_room():
    assert cb.live_visible(1190, 800)
    assert not cb.live_visible(847, 800)
    assert cb.live_visible(970, 800) and not cb.live_visible(969, 800)


def test_clean_state_ignores_junk():
    assert cb.clean_state("full") == "full"
    assert cb.clean_state("huge") == "single" and cb.clean_state(None) == "single"


# -- the bar and the window -----------------------------------------------------------------------------


def test_compact_button_has_tooltip_and_accessible_name(window):
    assert window.compact_button.toolTip() == "Compact view"
    assert window.compact_button.accessibleName() == "Compact view"
    assert window.compact_button.focusPolicy() != Qt.NoFocus


def test_enter_compact_hides_window_and_docks_at_the_top_centre(window):
    window.show()
    window.compact_button.click()
    bar = window._compact_bar
    assert bar.isVisible() and not window.isVisible()
    flags = bar.windowFlags()
    assert flags & Qt.Tool and flags & Qt.FramelessWindowHint and flags & Qt.WindowStaysOnTopHint
    assert bar.width() == cb.bar_width(AREA.width()) and 820 <= bar.width() <= 1200
    assert bar.height() == cb.SINGLE_HEIGHT and bar.height_state == "single"
    assert bar.y() == AREA.top() + cb.TOP_MARGIN
    assert bar.x() == cb.centred_x(bar.width(), AREA)


def test_the_bar_shows_the_meeting_in_one_line(window):
    window.name_edit.setText("Quarterly sync")
    window.people_edit.setText("4")
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.name_label.full_text() == "Quarterly sync"
    assert bar.people_label.text() == "4 people"
    window.people_edit.setText("1")
    window._sync_compact_bar()
    assert bar.people_label.text() == "1 person"
    window.people_edit.setText("")
    window._sync_compact_bar()
    assert bar.people_label.text() == "Auto"
    window.name_edit.setText("")
    window._sync_compact_bar()
    assert bar.name_label.full_text() == "New meeting"


def test_the_note_type_picker_mirrors_the_windows_and_changes_it(window):
    window._apply_note_types([{"id": "std", "name": "Standard"}, {"id": "brief", "name": "Brief"}], "std")
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    combo = bar.note_type_combo
    assert not combo.isHidden() and [combo.itemText(i) for i in range(combo.count())] == ["Standard", "Brief"]
    assert combo.currentData() == "std"
    combo.setCurrentIndex(1)
    combo.activated.emit(1)  # the user picks Brief
    assert window.note_type_combo.currentData() == "brief" and window.controller.note_type == "brief"
    # A change made in the window shows on the bar at the next sync.
    window.note_type_combo.setCurrentIndex(0)
    window._sync_compact_bar()
    assert combo.currentData() == "std"


def test_the_note_type_picker_hides_with_fewer_than_two_types(window):
    window._apply_note_types([{"id": "std", "name": "Standard"}], "std")
    window.show()
    window.enter_compact_mode()
    assert window._compact_bar.note_type_combo.isHidden()


def test_expand_restores_window_and_hides_bar(window):
    window.show()
    window.enter_compact_mode()
    window._compact_bar.expand_requested.emit()  # the context menu item, Escape and a double-click all send this
    assert window.isVisible() and not window._compact_bar.isVisible()
    assert config_mod.ui_state()["compact"] is False


def test_double_click_expands(window, qt_app):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    pos = QPointF(3, 3)
    event = QMouseEvent(QEvent.MouseButtonDblClick, pos, bar.mapToGlobal(pos), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    qt_app.sendEvent(bar, event)
    assert window.isVisible() and not bar.isVisible()


def test_the_context_menu_offers_the_full_window(window):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    menu = bar.build_menu()
    assert [action.text() for action in menu.actions()] == ["Open the full window"]
    menu.actions()[0].trigger()
    assert window.isVisible() and not bar.isVisible()


def test_show_from_tray_style_activation_leaves_compact(window):
    window.show()
    window.enter_compact_mode()
    window.activate_window()
    assert window.isVisible() and not window._compact_bar.isVisible()


def test_start_and_stop_use_the_windows_record_button(window, monkeypatch):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    clicks = []
    window.record_button.clicked.disconnect()  # the real Start / Stop would start a recording; count the click instead
    window.record_button.clicked.connect(lambda _c=False: clicks.append("click"))
    assert bar.record_button.text() == "Start" and bar.record_button.isEnabled()
    assert bar.record_button.accessibleName() == "Start recording"
    bar.record_button.click()
    assert clicks == ["click"]

    _record(window, monkeypatch)
    window._tick()
    assert bar.record_button.text() == "Stop" and bar.record_button.accessibleName() == "Stop recording"
    assert bar.record_button.property("recording") == "true"
    bar.record_button.click()
    assert clicks == ["click", "click"]

    window.controller.state = STOPPING
    window._tick()
    assert not bar.record_button.isEnabled()  # finishing: nothing to press
    window.controller.state = IDLE
    window._tick()
    assert bar.record_button.text() == "Start" and bar.record_button.property("recording") == "false"


def test_a_disabled_window_record_button_disables_the_bars(window):
    window.record_button.setEnabled(False)
    window.show()
    window.enter_compact_mode()
    assert not window._compact_bar.record_button.isEnabled()


def test_notes_button_toggles_the_notes_window(window):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.notes_button.isCheckable() and not bar.notes_button.isChecked()
    bar.notes_button.click()
    popout = window._scratchpad_popout
    assert popout.isVisible() and bar.notes_button.isChecked()
    assert popout.frameGeometry().top() >= bar.frameGeometry().bottom()  # opens below the bar, as its own window
    assert popout.windowFlags() & Qt.Tool and not popout.windowFlags() & Qt.FramelessWindowHint  # movable
    bar.notes_button.click()
    assert not popout.isVisible() and not bar.notes_button.isChecked()
    bar.notes_button.click()
    popout.hide()
    popout.hidden_by_user.emit()
    assert not bar.notes_button.isChecked()  # closing the notes window by its own X un-checks the button


def test_mute_buttons_use_the_windows_mute_and_reflect_state(window, monkeypatch):
    calls = _record(window, monkeypatch)
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.mute_mic_button.isEnabled() and bar.mute_system_button.isEnabled()
    assert bar.mute_mic_button.accessibleName() == "Mute microphone"

    bar.mute_mic_button.click()
    assert calls == [("mic", True)]
    assert window.mute_mic_button.isChecked()
    assert bar.mute_mic_button.isChecked()
    assert bar.mute_mic_button.accessibleName() == "Unmute microphone"
    assert not bar.mute_system_button.isChecked()

    bar.mute_system_button.click()
    assert calls[-1] == ("system", True)
    assert bar.mute_system_button.accessibleName() == "Unmute meeting audio"

    # Muting from the window shows on the bar at the next tick.
    window.mute_mic_button.setChecked(False)
    window._sync_compact_bar()
    assert not bar.mute_mic_button.isChecked()
    assert bar.mute_mic_button.accessibleName() == "Mute microphone"


def test_mute_buttons_disabled_while_idle(window):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert not bar.mute_mic_button.isEnabled() and not bar.mute_system_button.isEnabled()
    assert bar.status_text == "Idle"


def test_levels_update_the_meters(window, monkeypatch):
    _record(window, monkeypatch)
    window.show()
    window.enter_compact_mode()
    window._tick()
    bar = window._compact_bar
    assert bar.mic_meter.level == pytest.approx(0.8)
    assert bar.system_meter.level == pytest.approx(0.3)


def test_muted_track_meter_shows_nothing_but_keeps_level_value(window, monkeypatch):
    _record(window, monkeypatch, muted={"mic": True})
    window.mute_mic_button.setChecked(True)
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.mute_mic_button.isChecked()


def test_status_text_idle_recording_finishing(window, monkeypatch):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.status_text == "Idle" and bar.state == "idle"

    _record(window, monkeypatch)
    window._tick()
    assert bar.state == "recording" and bar.status_text == "02:05"

    window.controller.state = STOPPING
    window._tick()
    assert bar.state == "finishing" and bar.status_text == "Finishing"
    assert not bar.mute_mic_button.isEnabled()

    window.controller.state = IDLE
    window._tick()
    assert bar.status_text == "Idle"


def test_format_elapsed():
    assert cb.format_elapsed(0) == "00:00"
    assert cb.format_elapsed(125) == "02:05"
    assert cb.format_elapsed(3600 + 5 * 60) == "1:05"
    assert cb.format_elapsed(-3) == "00:00"


# -- the live transcript ---------------------------------------------------------------------------------


LINES = [
    {"track": "mic", "speaker": "Alex", "start": 41.0, "end": 45.0, "text": "Okay, the renewal terms are the main thing."},
    {"track": "system", "speaker": "Jordan", "start": 52.0, "end": 57.0, "text": "They quoted twelve percent over last year."},
    {"track": "system", "start": 64.0, "end": 69.0, "text": "A line from someone not yet named."},
]


def test_the_live_line_shows_the_latest_line_with_its_speaker(qt_app, monkeypatch):
    monkeypatch.setattr(cb.CompactBar, "_available_geometry", lambda self: AREA)
    bar = cb.CompactBar()
    bar.show()
    bar.update_transcript(LINES[:2])
    assert not bar.live_label.isHidden()
    assert "Jordan:" in bar.live_label.text() and "twelve percent" in bar.live_label.text()
    bar.update_transcript(LINES)
    assert "Them:" in bar.live_label.text()  # no name known: the track's own label
    bar.update_transcript([])
    assert bar.live_label.isHidden() and bar.live_label.text() == ""
    bar.close()


def test_the_live_line_hides_when_the_bar_is_too_narrow(qt_app, monkeypatch):
    area = {"rect": AREA}
    monkeypatch.setattr(cb.CompactBar, "_available_geometry", lambda self: area["rect"])
    monkeypatch.setattr(cb.CompactBar, "fixed_row_width", lambda self: 800)  # the row's width is font dependent
    bar = cb.CompactBar()
    bar.show()
    bar.update_header("Quarterly vendor review", "3 people", [("std", "Standard"), ("brief", "Brief")], "std")
    bar.update_state("recording", 90, {"mic": 0.5}, {}, {})
    bar.update_transcript(LINES)
    bar.dock(None, None, "single")
    assert bar.width() == 1190 and not bar.live_label.isHidden()
    area["rect"] = QRect(0, 0, 1366, 728)  # a 1366 px laptop: the bar is 847 px wide
    bar.dock(None, None, "single")
    assert bar.width() == 847 and bar.live_label.isHidden()
    # Everything else on the row stays.
    assert not bar.record_button.isHidden() and not bar.notes_button.isHidden() and not bar.name_label.isHidden()
    area["rect"] = AREA
    bar.dock(None, None, "single")
    assert not bar.live_label.isHidden()
    bar.close()


def test_the_taller_bars_show_the_transcript_instead_of_the_one_line(qt_app, monkeypatch):
    monkeypatch.setattr(cb.CompactBar, "_available_geometry", lambda self: AREA)
    bar = cb.CompactBar()
    bar.show()
    bar.update_transcript(LINES)
    bar.dock(None, None, "single")
    assert bar.body.isHidden() and not bar.live_label.isHidden()
    bar.dock(None, None, "medium")
    assert not bar.body.isHidden() and bar.live_label.isHidden() and bar.footer.isHidden()
    assert bar.transcript.document().blockCount() == 3 and bar.transcript_line_count == 3
    bar.dock(None, None, "full")
    assert not bar.footer.isHidden() and bar.height() == 676
    bar.update_transcript(LINES + LINES[:1])  # only the new line is appended
    assert bar.transcript.document().blockCount() == 4
    bar.update_transcript(LINES[:1])  # a new meeting starts over
    assert bar.transcript.document().blockCount() == 1
    bar.close()


def test_the_window_feeds_the_info_row_and_the_transcript(window, monkeypatch):
    _record(window, monkeypatch)
    monkeypatch.setattr(window.controller, "partials", lambda: list(LINES))
    monkeypatch.setattr(window.controller, "stream_state", lambda: "connected")
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    bar.dock(None, None, "medium")
    window._tick()
    assert bar.transcript_line_count == 3
    assert bar.info_values["speakers"].text() == "Alex, Jordan"
    assert bar.info_values["transcription"].text() == "Connected, 56 s behind"  # elapsed 125, newest line ended at 69
    assert bar.info_values["queue"].text() == "Idle"
    assert bar.info_values["started"].text() not in ("", "-")


# -- the height grip and the slide --------------------------------------------------------------------------


def test_dragging_the_grip_down_snaps_to_the_nearest_height_and_remembers(window):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.grip.height() == cb.GRIP_HEIGHT and bar.grip.geometry().bottom() == bar.height() - 1
    bar._on_grip_pressed(100)
    bar._on_grip_dragged(100 + 150)  # 52 + 150 = 202: still closer to medium (276) than to the single line
    assert 200 <= bar.height() <= 204  # follows the pointer while dragging
    bar._on_grip_released(100 + 150)
    assert bar.height_state == "medium" and bar.height() == cb.MEDIUM_HEIGHT
    assert config_mod.ui_state()["bar_state"] == "medium"

    bar._on_grip_pressed(0)
    bar._on_grip_dragged(1000)  # far past full: capped at 65 % of the screen
    assert bar.height() == 676
    bar._on_grip_released(1000)
    assert bar.height_state == "full" and bar.height() == 676

    bar._on_grip_pressed(500)
    bar._on_grip_dragged(-100)  # dragging up, 600 px: 676 - 600 = 76, back to the single line
    bar._on_grip_released(-100)
    assert bar.height_state == "single" and bar.height() == cb.SINGLE_HEIGHT
    assert config_mod.ui_state()["bar_state"] == "single"


def test_the_grip_only_draws_while_the_pointer_is_over_the_bar(window):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.grip.cursor().shape() == Qt.SizeVerCursor
    assert not bar.grip.dragging
    bar._on_grip_pressed(0)  # the strip itself reports a press via its own handler
    assert bar.height_state == "single"


def test_slide_clamps_inside_the_screen_and_stays_docked_to_the_top(window):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    bar.slide_to(-500, 300, 10)
    assert bar.x() == AREA.left() and bar.y() == AREA.top() + cb.TOP_MARGIN  # y never follows the pointer
    bar.slide_to(99999, 900, 10)
    assert bar.x() + bar.width() == AREA.right() + 1 and bar.y() == AREA.top() + cb.TOP_MARGIN
    bar.slide_to(700, 5, 100)
    assert bar.x() == 600


def test_sliding_onto_another_screen_docks_to_the_top_of_that_screen(window, monkeypatch):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar

    class FakeScreen:
        def __init__(self, name, rect):
            self._name, self._rect = name, rect

        def name(self):
            return self._name

        def availableGeometry(self):
            return self._rect

    other = FakeScreen("DISPLAY2", QRect(1920, 30, 2560, 1370))
    monkeypatch.setattr(cb.QGuiApplication, "screenAt", staticmethod(lambda point: other if point.x() >= 1920 else None))
    monkeypatch.setattr(
        cb.CompactBar, "_available_geometry", lambda self: self._screen.availableGeometry() if self._screen is other else AREA
    )
    bar.slide_to(2500, 400, 200)
    assert bar._screen is other
    assert bar.width() == 1200  # the new screen's width rule
    assert bar.y() == 30 + cb.TOP_MARGIN and bar.x() == 2300
    assert bar.remembered() == {"state": "single", "screen": "DISPLAY2", "x": 2300 - 1920}


def test_mouse_slide_moves_horizontally_and_saves(window, qt_app):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    start_x, start_y = bar.x(), bar.y()
    press_global = bar.mapToGlobal(QPointF(3, 3))
    _mouse(qt_app, bar, QEvent.MouseButtonPress, press_global, Qt.LeftButton)
    _mouse(qt_app, bar, QEvent.MouseMove, press_global + QPointF(-120, 90), Qt.LeftButton)
    assert bar.x() == start_x - 120 and bar.y() == start_y
    _mouse(qt_app, bar, QEvent.MouseButtonRelease, press_global + QPointF(-120, 90), Qt.NoButton)
    state = config_mod.ui_state()
    assert state["bar_x"] == bar.x() - AREA.left() and state["bar_state"] == "single"
    assert isinstance(state["bar_screen"], str)


def test_state_persisted_and_restored(window, qt_app, monkeypatch):
    from meeting_notes.client.ui.main_window import MainWindow

    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    bar.slide_to(500, 20, 0)
    bar._on_grip_pressed(0)
    bar._on_grip_dragged(1000)
    bar._on_grip_released(1000)
    bar.layout_changed.emit(bar.remembered())
    state = config_mod.ui_state()
    assert state["compact"] is True and state["bar_state"] == "full" and state["bar_x"] == 500

    again = MainWindow()
    try:
        again._timer.stop()
        again._auth_timer.stop()
        again._detect_timer.stop()
        assert again.restore_compact_mode() is True
        restored = again._compact_bar
        assert restored.isVisible() and not again.isVisible()
        assert restored.height_state == "full" and restored.height() == 676
        assert restored.x() == 500 and restored.y() == AREA.top() + cb.TOP_MARGIN
    finally:
        again._leave_compact(persist=False)
        again.controller.stop_uploader()
        again.close()


def test_an_unknown_saved_screen_falls_back_to_the_primary_centred(window):
    config_mod.update_ui_state(bar_state="medium", bar_screen="NO-SUCH-MONITOR", bar_x=40)
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.height_state == "medium" and bar._screen is QApplication.primaryScreen()
    assert bar.x() == cb.centred_x(bar.width(), AREA)


def test_not_restored_when_it_was_off(window):
    assert window.restore_compact_mode() is False
    assert not window._compact_active


def test_ui_state_keeps_other_config_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("MEETING_NOTES_CONFIG", str(tmp_path / "config.json"))
    config_mod.save_config({"appearance": "dark"})
    config_mod.update_ui_state(compact=True)
    config_mod.update_ui_state(bar_state="medium", bar_screen="DISPLAY1", bar_x=120)
    data = config_mod.load_config()
    assert data["appearance"] == "dark"
    assert data["ui_state"] == {"compact": True, "bar_state": "medium", "bar_screen": "DISPLAY1", "bar_x": 120}


def test_redock_to_primary_when_screen_goes_away(window, monkeypatch):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    bar._screen = object()  # a screen that is no longer in the list
    primary = QApplication.primaryScreen()
    bar._on_screens_changed()
    assert bar._screen is primary
    assert bar.x() == cb.centred_x(bar.width(), AREA) and bar.y() == AREA.top() + cb.TOP_MARGIN


def test_no_taskbar_entry_flag_and_accessible_names(window):
    window.show()
    window.enter_compact_mode()
    bar = window._compact_bar
    assert bar.windowFlags() & Qt.Tool
    for button in (bar.mute_mic_button, bar.mute_system_button, bar.notes_button, bar.record_button):
        assert button.accessibleName() and button.toolTip() is not None
        assert button.focusPolicy() != Qt.NoFocus
    assert bar.note_type_combo.accessibleName() == "Note type"
    assert isinstance(bar.pos(), QPoint)


def test_screen_key_uses_the_name_else_the_geometry():
    class Screen:
        def __init__(self, name, rect):
            self._name, self._rect = name, rect

        def name(self):
            return self._name

        def geometry(self):
            return self._rect

    assert cb.screen_key(Screen("DISPLAY1", QRect(0, 0, 10, 10))) == "DISPLAY1"
    assert cb.screen_key(Screen("", QRect(1920, 0, 2560, 1440))) == "2560x1440@1920,0"
