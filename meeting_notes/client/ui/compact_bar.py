"""Compact view: a slim always-on-top bar docked to the top edge of a screen.

The main window hides while it is up. One line shows the meeting (name, people, note type), Start / Stop, the two
audio sides with level meters, the recording dot and elapsed time, a Notes button and the latest live-transcript
line. A grip at the bottom edge (shown on hover) drags the bar taller: on release it snaps to the nearest of three
heights, a single line, a medium bar (a row of meeting info and about six transcript lines) or a full one (about
65 % of the screen, scrolling transcript). Dragging the bar itself slides it along the top edge, and across to the
top edge of any other monitor; it is always docked to the top of the screen it is on.

The bar owns no recording state: the window pushes it in on its own tick (:meth:`CompactBar.update_state`,
:meth:`update_header`, :meth:`update_info`, :meth:`update_transcript`) and handles the signals with its existing
handlers, so the tray, remote control and the mute buttons keep one code path.

The geometry rules (width, snap, clamping, which screen) are plain functions so they test without a display.
"""

from __future__ import annotations

import logging
from html import escape
from typing import Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from meeting_notes.client.ui import theme
from meeting_notes.client.ui.icons import icon_size, make_icon

log = logging.getLogger("meeting_notes.client.compact_bar")

CORNER_RADIUS = 12
TOP_MARGIN = 5          # gap between the screen's top edge (its available area) and the bar
ROW_HEIGHT = 48
SINGLE_HEIGHT = 52      # the one-line bar: the row plus a little room for the grip
GRIP_HEIGHT = 12        # the bottom strip that drags the height
MEDIUM_HEIGHT = 276
FULL_FRACTION = 0.65    # the full bar's height, of the screen's available height
WIDTH_FRACTION = 0.62
MIN_WIDTH = 820
MAX_WIDTH = 1200
SCREEN_GAP = 12         # smallest gap left beside the bar on a screen narrower than MIN_WIDTH
LIVE_MIN_WIDTH = 170    # the live-transcript line hides when it would get less than this
METER_HEIGHT = 24
METER_WIDTH = 6
BUTTON_SIZE = 26
NAME_MAX_WIDTH = 220
MEDIUM_LINES = 6

STATE_IDLE = "idle"
STATE_RECORDING = "recording"
STATE_FINISHING = "finishing"

HEIGHT_SINGLE = "single"
HEIGHT_MEDIUM = "medium"
HEIGHT_FULL = "full"
HEIGHT_STATES = (HEIGHT_SINGLE, HEIGHT_MEDIUM, HEIGHT_FULL)


# -- geometry rules (pure) ---------------------------------------------------------------


def format_elapsed(seconds: float) -> str:
    """``mm:ss`` under an hour, ``h:mm`` from one hour on (also used by the menu-bar icon's menu)."""
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}:{(seconds % 3600) // 60:02d}"
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def bar_width(area_width: int) -> int:
    """About 62 % of the screen, clamped to 820..1200 px; a screen narrower than that gets the bar fitted inside."""
    width = max(MIN_WIDTH, min(MAX_WIDTH, round(int(area_width) * WIDTH_FRACTION)))
    return max(1, min(width, int(area_width) - 2 * SCREEN_GAP))


def snap_heights(area_height: int) -> Dict[str, int]:
    """The three resting heights on a screen whose available height is ``area_height``."""
    full = max(SINGLE_HEIGHT + 2, round(int(area_height) * FULL_FRACTION))
    medium = max(SINGLE_HEIGHT + 1, min(MEDIUM_HEIGHT, (SINGLE_HEIGHT + full) // 2))
    return {HEIGHT_SINGLE: SINGLE_HEIGHT, HEIGHT_MEDIUM: medium, HEIGHT_FULL: full}


def snap_state(height: float, area_height: int) -> str:
    """Where a released drag lands: the nearest of single, medium and full (a tie goes to the smaller)."""
    heights = snap_heights(area_height)
    return min(HEIGHT_STATES, key=lambda name: (abs(heights[name] - float(height)), heights[name]))


def clean_state(value) -> str:
    return value if value in HEIGHT_STATES else HEIGHT_SINGLE


def clamp_x(x: int, width: int, area: QRect) -> int:
    """Keep the bar inside the area's left and right edges."""
    return max(area.left(), min(int(x), area.right() + 1 - int(width)))


def centred_x(width: int, area: QRect) -> int:
    return clamp_x(area.left() + (area.width() - int(width)) // 2, width, area)


def dock_position(area: QRect, width: int, x: int) -> Tuple[int, int]:
    """Top-left of the bar: ``x`` clamped inside the area, flush to the top of it."""
    return clamp_x(x, width, area), area.top() + TOP_MARGIN


def screen_index_at(rects: Sequence[QRect], x: int, y: int) -> Optional[int]:
    """The index of the screen rectangle holding the point, else ``None``."""
    for index, rect in enumerate(rects):
        if rect.contains(int(x), int(y)):
            return index
    return None


def screen_key(screen) -> str:
    """What identifies a monitor across restarts: its name, or (when the platform gives none) its geometry."""
    try:
        name = str(screen.name() or "")
        if name:
            return name
        rect = screen.geometry()
        return f"{rect.width()}x{rect.height()}@{rect.x()},{rect.y()}"
    except Exception:  # noqa: BLE001 - a screen going away
        return ""


def pick_screen(names: Sequence[str], primary: int, saved_name) -> Tuple[int, bool]:
    """Which screen a remembered bar goes to: ``(index, found)``. A saved name that is gone means the primary."""
    primary = max(0, min(int(primary), len(names) - 1))
    for index, name in enumerate(names):
        if saved_name and name == saved_name:
            return index, True
    return primary, False


def x_on_screen(area: QRect, saved_x, found: bool) -> int:
    """The absolute x for a remembered offset on ``area``; centred when the screen was not found or x is unusable."""
    width = bar_width(area.width())
    if not found:
        return centred_x(width, area)
    try:
        return clamp_x(area.left() + int(saved_x), width, area)
    except (TypeError, ValueError):
        return centred_x(width, area)


def place_bar(
    screens: Sequence[Tuple[str, QRect]], primary: int, saved_name, saved_x
) -> Tuple[int, int]:
    """Where a bar remembered as (screen name, x) goes now: ``(screen index, x)``.

    ``screens`` are the (name, available rectangle) pairs; ``saved_x`` is an offset from the left of the saved
    screen. A saved screen that is gone, or a missing or bad x, means the primary screen, centred.
    """
    index, found = pick_screen([name for name, _rect in screens], primary, saved_name)
    return index, x_on_screen(screens[index][1], saved_x, found)


def live_visible(width: int, fixed_width: int) -> bool:
    """Whether the live-transcript line has room: the bar's width less everything else on the row."""
    return int(width) - int(fixed_width) >= LIVE_MIN_WIDTH


def speaker_label(item: dict) -> str:
    speaker = str(item.get("speaker") or "").strip()
    if speaker:
        return speaker
    return "You" if item.get("track") == "mic" else "Them"


def stamp(seconds) -> str:
    try:
        seconds = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        seconds = 0
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class _Dot(QWidget):
    """The status dot: red (pulsing while recording), amber while finishing, grey when idle."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(11, 11)
        self._state = STATE_IDLE
        self._phase = 1.0
        self._tick = 0
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._pulse)

    def set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        self._phase = 1.0
        self._tick = 0
        if state == STATE_RECORDING and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().showEvent(event)
        if self._state == STATE_RECORDING:
            self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().hideEvent(event)
        self._timer.stop()

    def _pulse(self) -> None:
        self._tick = (self._tick + 1) % 16
        self._phase = 0.55 + 0.45 * abs(8 - self._tick) / 8.0
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        tokens = theme.tokens()
        if self._state == STATE_RECORDING:
            colour = QColor(tokens["danger"])
            colour.setAlphaF(self._phase)
        elif self._state == STATE_FINISHING:
            colour = QColor(tokens["warn_icon"])
        else:
            colour = QColor(tokens["disabled"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(colour)
        painter.drawEllipse(QRectF(1, 1, 9, 9))
        painter.end()


class _Meter(QWidget):
    """A small vertical level bar: level 0..1 fills from the bottom; empty when the track is muted."""

    def __init__(self, track: str, parent=None):
        super().__init__(parent)
        self.track = track
        self.setFixedSize(METER_WIDTH, METER_HEIGHT)
        self._level = 0.0
        self._muted = False
        self._live = False

    @property
    def level(self) -> float:
        return self._level

    def set_level(self, level: float, muted: bool = False, live: bool = True) -> None:
        try:
            level = float(level or 0.0)
        except (TypeError, ValueError):
            level = 0.0
        level = max(0.0, min(1.0, level))
        if (level, muted, live) == (self._level, self._muted, self._live):
            return
        self._level, self._muted, self._live = level, bool(muted), bool(live)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        tokens = theme.tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(tokens["border_strong"]))
        painter.drawRoundedRect(rect, 3, 3)
        if self._muted or not self._live:
            painter.end()
            return
        key = "meter_you" if self.track == "mic" else "meter_them"
        painter.setBrush(QColor(tokens[key]))
        # A little headroom curve so quiet speech is still visible.
        shown = self._level ** 0.6
        height = max(0.0, rect.height() * shown)
        if self._level > 0.005:
            height = max(height, 3.0)
            painter.drawRoundedRect(QRectF(0, rect.height() - height, rect.width(), height), 3, 3)
        painter.end()


class _ElideLabel(QLabel):
    """A label that cuts long text with an ellipsis instead of widening the row; the full text is its tooltip."""

    def __init__(self, parent=None, max_width: int = NAME_MAX_WIDTH):
        super().__init__(parent)
        self._full = ""
        self._max_width = max_width
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

    def set_full_text(self, text: str, tooltip: Optional[str] = None) -> None:
        self._full = text
        self.setToolTip(text if tooltip is None else tooltip)
        self._elide()
        self.updateGeometry()

    def full_text(self) -> str:
        return self._full

    def sizeHint(self):  # noqa: D401 - Qt naming
        hint = super().sizeHint()
        width = min(self._max_width, self.fontMetrics().horizontalAdvance(self._full) + 4)
        hint.setWidth(max(40, width))
        return hint

    def minimumSizeHint(self):  # noqa: D401 - Qt naming
        hint = super().minimumSizeHint()
        hint.setWidth(40)
        return hint

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(10, self.width()))
        if self.text() != shown:
            self.setText(shown)


class _Grip(QWidget):
    """The bottom strip: a pill that shows while the pointer is over the bar; dragging it changes the height."""

    pressed = Signal(int)   # global y at press
    dragged = Signal(int)   # global y while dragging
    released = Signal(int)  # global y at release

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(GRIP_HEIGHT)
        self.setCursor(Qt.SizeVerCursor)
        self.setToolTip("Drag down for more, up for less")
        self._down = False

    @property
    def dragging(self) -> bool:
        return self._down

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        owner = self.parentWidget()
        if not (self._down or (owner is not None and owner.underMouse())):
            return
        t = theme.tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(t["muted"] if self._down else t["border_strong"]))
        painter.drawRoundedRect(QRectF((self.width() - 44) / 2, self.height() - 8, 44, 4), 2, 2)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.LeftButton:
            self._down = True
            self.pressed.emit(int(event.globalPosition().y()))
            self.update()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._down:
            self.dragged.emit(int(event.globalPosition().y()))
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._down and event.button() == Qt.LeftButton:
            self._down = False
            self.released.emit(int(event.globalPosition().y()))
            self.update()
            event.accept()
        else:
            super().mouseReleaseEvent(event)


INFO_FIELDS = (
    ("started", "Started"),
    ("speakers", "Speakers heard"),
    ("transcription", "Transcription"),
    ("queue", "Queue"),
    ("note_type", "Note type"),
)


class CompactBar(QWidget):
    """The bar. Signals only; the window decides what a mute, a Start or an expand means."""

    expand_requested = Signal()
    notes_requested = Signal()  # show or hide the notes scratchpad window
    mute_requested = Signal(str, bool)  # track ("mic" | "system"), want muted
    record_requested = Signal()  # Start or Stop
    note_type_selected = Signal(str)  # a note type id
    layout_changed = Signal(dict)  # {"state", "screen", "x"}: after a drag finished, to remember

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("compactBar")
        self.setWindowTitle("Meeting Notes")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAccessibleName("Meeting Notes top bar")

        self._screen = None
        self._height_state = HEIGHT_SINGLE
        self._state = STATE_IDLE
        self._muted: Dict[str, bool] = {"mic": False, "system": False}
        self._slide_dx: Optional[int] = None
        self._grip_start: Optional[Tuple[int, int]] = None  # (global y at press, height at press)
        self._live_text = ""
        self._line_count = 0
        self._note_items: List[Tuple[str, str]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, SINGLE_HEIGHT - ROW_HEIGHT)
        outer.setSpacing(0)

        # -- the one line ------------------------------------------------------------------------------
        self.row = QWidget()
        self.row.setObjectName("barRow")
        self.row.setFixedHeight(ROW_HEIGHT)
        row = QHBoxLayout(self.row)
        row.setContentsMargins(16, 0, 12, 0)
        row.setSpacing(12)
        self._row_layout = row

        self.name_label = _ElideLabel()
        self.name_label.setObjectName("barName")
        self.name_label.setAccessibleName("Meeting name")
        row.addWidget(self.name_label)

        self.people_icon = QLabel()
        self.people_icon.setFixedSize(15, 15)
        self.people_label = QLabel("")
        self.people_label.setObjectName("barChip")
        self.people_label.setAccessibleName("People in the meeting")
        chip = QHBoxLayout()
        chip.setSpacing(6)
        chip.setContentsMargins(0, 0, 0, 0)
        chip.addWidget(self.people_icon)
        chip.addWidget(self.people_label)
        self.people_chip = QWidget()
        self.people_chip.setLayout(chip)
        row.addWidget(self.people_chip)

        self.note_type_combo = QComboBox()
        self.note_type_combo.setObjectName("barType")
        self.note_type_combo.setAccessibleName("Note type")
        self.note_type_combo.setToolTip("The note type decides how the notes are written and where they are saved")
        self.note_type_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.note_type_combo.setFocusPolicy(Qt.StrongFocus)
        self.note_type_combo.setVisible(False)
        self.note_type_combo.activated.connect(self._on_type_activated)
        row.addWidget(self.note_type_combo)

        self.record_button = QPushButton("Start")
        self.record_button.setObjectName("barRecord")
        self.record_button.setProperty("recording", "false")
        self.record_button.setAccessibleName("Start recording")
        self.record_button.setCursor(Qt.PointingHandCursor)
        self.record_button.setIconSize(icon_size(16))
        self.record_button.setFocusPolicy(Qt.StrongFocus)
        self.record_button.clicked.connect(lambda _c=False: self.record_requested.emit())
        row.addWidget(self.record_button)

        self.mic_meter = _Meter("mic")
        self.system_meter = _Meter("system")
        self.mic_meter.setAccessibleName("Microphone level")
        self.system_meter.setAccessibleName("Meeting audio level")
        self.mute_mic_button = self._make_mute_button("mic")
        self.mute_system_button = self._make_mute_button("system")
        self.mute_mic_button.toggled.connect(lambda checked: self._on_toggled("mic", checked))
        self.mute_system_button.toggled.connect(lambda checked: self._on_toggled("system", checked))
        meters = QHBoxLayout()
        meters.setSpacing(2)
        meters.setContentsMargins(0, 0, 0, 0)
        for button, meter in ((self.mute_mic_button, self.mic_meter), (self.mute_system_button, self.system_meter)):
            meters.addWidget(button)
            meters.addWidget(meter)
            meters.addSpacing(4)
        self.meters_box = QWidget()
        self.meters_box.setLayout(meters)
        row.addWidget(self.meters_box)

        self.dot = _Dot()
        self.time_label = QLabel("Idle")
        self.time_label.setObjectName("barTime")
        self.time_label.setAccessibleName("Recording status")
        self.time_label.setMinimumWidth(52)
        time_font = self.time_label.font()
        theme.enable_tabular(time_font)
        self.time_label.setFont(time_font)
        clock = QHBoxLayout()
        clock.setSpacing(7)
        clock.setContentsMargins(0, 0, 0, 0)
        clock.addWidget(self.dot)
        clock.addWidget(self.time_label)
        self.clock_box = QWidget()
        self.clock_box.setLayout(clock)
        row.addWidget(self.clock_box)

        self.notes_button = QToolButton()
        self.notes_button.setObjectName("barNotes")
        self.notes_button.setText("Notes")
        self.notes_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.notes_button.setCheckable(True)
        self.notes_button.setToolTip("Your notes")
        self.notes_button.setAccessibleName("Show your notes")
        self.notes_button.setFocusPolicy(Qt.StrongFocus)
        self.notes_button.setCursor(Qt.PointingHandCursor)
        self.notes_button.setIconSize(icon_size(16))
        self.notes_button.clicked.connect(lambda _c=False: self.notes_requested.emit())
        row.addWidget(self.notes_button)

        self.live_label = QLabel("")
        self.live_label.setObjectName("barLive")
        self.live_label.setAccessibleName("Latest live transcript line")
        self.live_label.setTextFormat(Qt.RichText)
        self.live_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.live_label.setMinimumWidth(0)
        self.live_label.setVisible(False)
        row.addWidget(self.live_label, 1)
        row.addStretch(0)
        outer.addWidget(self.row)

        # -- the body: meeting info, then the live transcript (medium and full) -----------------------------
        self.body = QWidget()
        self.body.setObjectName("barBody")
        body = QVBoxLayout(self.body)
        body.setContentsMargins(8, 0, 8, GRIP_HEIGHT - (SINGLE_HEIGHT - ROW_HEIGHT))
        body.setSpacing(0)
        self.info_box = QWidget()
        self.info_box.setObjectName("barInfo")
        info = QHBoxLayout(self.info_box)
        info.setContentsMargins(8, 8, 8, 8)
        info.setSpacing(26)
        self.info_values: Dict[str, QLabel] = {}
        for key, caption in INFO_FIELDS:
            cell = QVBoxLayout()
            cell.setSpacing(1)
            small = QLabel(caption)
            small.setObjectName("barCaption")
            value = QLabel("-")
            value.setObjectName("barValue")
            value.setAccessibleName(caption)
            self.info_values[key] = value
            cell.addWidget(small)
            cell.addWidget(value)
            info.addLayout(cell)
        info.addStretch(1)
        body.addWidget(self.info_box)
        self.transcript = QTextEdit()
        self.transcript.setObjectName("barTranscript")
        self.transcript.setAccessibleName("Live transcript")
        self.transcript.setReadOnly(True)
        self.transcript.setFrameShape(QTextEdit.NoFrame)
        self.transcript.setPlaceholderText("The live transcript shows here while recording.")
        self.transcript.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.transcript.setMinimumHeight(0)
        body.addWidget(self.transcript, 1)
        self.footer = QWidget()
        self.footer.setObjectName("barFooter")
        foot = QHBoxLayout(self.footer)
        foot.setContentsMargins(10, 4, 10, 4)
        self.footer_title = QLabel("Live transcript")
        self.footer_title.setObjectName("barCaption")
        self.footer_scroll = QLabel("Auto-scroll on")
        self.footer_scroll.setObjectName("barCaption")
        foot.addWidget(self.footer_title)
        foot.addStretch(1)
        foot.addWidget(self.footer_scroll)
        body.addWidget(self.footer)
        self.body.setVisible(False)
        outer.addWidget(self.body)
        self.transcript.verticalScrollBar().valueChanged.connect(lambda _v: self._sync_autoscroll_label())

        self.grip = _Grip(self)
        self.grip.pressed.connect(self._on_grip_pressed)
        self.grip.dragged.connect(self._on_grip_dragged)
        self.grip.released.connect(self._on_grip_released)

        self._refresh_mute_buttons()
        self.apply_theme()
        theme.manager().changed.connect(lambda _name: self.apply_theme())
        self._connect_screens()
        self._apply_geometry()

    # -- building ----------------------------------------------------------------------

    def _make_mute_button(self, track: str) -> QToolButton:
        button = QToolButton()
        button.setObjectName("barMute")
        button.setCheckable(True)
        button.setEnabled(False)
        button.setFocusPolicy(Qt.StrongFocus)
        button.setCursor(Qt.PointingHandCursor)
        button.setIconSize(icon_size(16))
        button.setFixedSize(BUTTON_SIZE, BUTTON_SIZE)
        button.setProperty("track", track)
        return button

    def apply_theme(self) -> None:
        t = theme.tokens()
        self.setStyleSheet(
            f"""
            QLabel {{ background: transparent; color: {t['text']}; }}
            QLabel#barName {{ font-size: 14px; font-weight: 600; }}
            QLabel#barChip {{ color: {t['text2']}; }}
            QLabel#barTime {{ font-weight: 600; }}
            QLabel#barLive {{ color: {t['text2']}; }}
            QLabel#barCaption {{ color: {t['muted']}; font-size: 11px; }}
            QLabel#barValue {{ color: {t['text']}; font-weight: 500; }}
            QWidget#barInfo {{ background: transparent; border-bottom: 1px solid {t['border']}; }}
            QWidget#barFooter {{ background: {t['panel']}; border-top: 1px solid {t['border']};
                border-bottom-left-radius: 8px; border-bottom-right-radius: 8px; }}
            QTextEdit#barTranscript {{ background: {t['bg']}; color: {t['text']}; border: none; padding: 6px 8px; }}
            QComboBox#barType {{
                background: {t['panel']}; color: {t['text']}; border: 1px solid {t['border_strong']};
                border-radius: 6px; padding: 4px 8px; min-height: 18px;
            }}
            QComboBox#barType:focus {{ border: 2px solid {t['accent']}; padding: 3px 7px; }}
            QComboBox#barType QAbstractItemView {{
                background: {t['raised']}; color: {t['text']}; selection-background-color: {t['accent_soft']};
                selection-color: {t['accent_text']}; border: 1px solid {t['border_strong']};
            }}
            QPushButton#barRecord {{
                background: {t['accent']}; color: {t['on_accent']}; border: 1px solid {t['accent']};
                border-radius: 6px; padding: 6px 14px; font-weight: 600; min-width: 46px;
            }}
            QPushButton#barRecord[recording="true"] {{
                background: {t['danger']}; color: {t['on_danger']}; border: 1px solid {t['danger']};
            }}
            QPushButton#barRecord:disabled {{
                background: transparent; color: {t['disabled']}; border: 1px solid {t['border_strong']};
            }}
            QPushButton#barRecord:focus {{ border: 2px solid {t['text']}; padding: 5px 13px; }}
            QToolButton#barMute, QToolButton#barNotes {{
                background: transparent; border: 1px solid transparent; border-radius: 6px; color: {t['text']};
            }}
            QToolButton#barNotes {{ padding: 5px 10px; font-weight: 500; }}
            QToolButton#barMute:hover, QToolButton#barNotes:hover {{ background: {t['panel_hover']}; }}
            QToolButton#barMute:pressed, QToolButton#barNotes:pressed {{ background: {t['border']}; }}
            QToolButton#barMute:focus, QToolButton#barNotes:focus {{ border: 2px solid {t['accent']}; }}
            QToolButton#barNotes:checked {{ background: {t['accent_soft']}; color: {t['accent_text']}; }}
            QToolButton#barMute:checked {{ background: {t['danger_soft']}; border: 1px solid {t['danger_border']}; }}
            QToolButton#barMute:disabled {{ background: transparent; border: 1px solid transparent; }}
            """
        )
        self.people_icon.setPixmap(make_icon("people", t["muted"], t["muted"], 15).pixmap(15, 15))
        self.notes_button.setIcon(make_icon("notes", None, None, 16))
        self._refresh_record_look()
        self._refresh_mute_buttons()
        self._restyle_time()
        self.update()

    def _refresh_mute_buttons(self) -> None:
        t = theme.tokens()
        for track, button, on, off, who in (
            ("mic", self.mute_mic_button, "mic-off", "mic", "microphone"),
            ("system", self.mute_system_button, "speaker-off", "speaker", "meeting audio"),
        ):
            muted = self._muted[track]
            glyph = on if muted else off
            colour = t["danger_text"] if muted else None
            button.setIcon(make_icon(glyph, colour, size=16))
            action = "Unmute" if muted else "Mute"
            button.setAccessibleName(f"{action} {who}")
            button.setToolTip(f"{action} {who}")

    def _refresh_record_look(self) -> None:
        t = theme.tokens()
        recording = self._state in (STATE_RECORDING, STATE_FINISHING)
        on = t["on_danger"] if recording else t["on_accent"]
        self.record_button.setIcon(make_icon("stop" if recording else "mic", on, t["icon_disabled"], 16))
        self.record_button.setProperty("recording", "true" if recording else "false")
        style = self.record_button.style()
        style.unpolish(self.record_button)
        style.polish(self.record_button)

    def _restyle_time(self) -> None:
        """Idle and Finishing read quietly (muted, regular); the elapsed time is bold."""
        quiet = self._state != STATE_RECORDING
        self.time_label.setStyleSheet(f"color: {theme.tokens()['muted']}; font-weight: 500;" if quiet else "")

    # -- state pushed by the window --------------------------------------------------

    def set_notes_open(self, shown: bool) -> None:
        """Mark the Notes button as on while the notes window is showing."""
        self.notes_button.setChecked(bool(shown))
        self.notes_button.setAccessibleName("Hide your notes" if shown else "Show your notes")

    @property
    def status_text(self) -> str:
        return self.time_label.text()

    @property
    def state(self) -> str:
        return self._state

    @property
    def height_state(self) -> str:
        return self._height_state

    def update_state(
        self,
        state: str,
        elapsed: float = 0.0,
        levels: Optional[Dict[str, float]] = None,
        muted: Optional[Dict[str, bool]] = None,
        mute_enabled: Optional[Dict[str, bool]] = None,
        record_enabled: bool = True,
    ) -> None:
        previous = self._state
        self._state = state
        self.dot.set_state(state)
        if state == STATE_RECORDING:
            text = format_elapsed(elapsed)
        elif state == STATE_FINISHING:
            text = "Finishing"
        else:
            text = "Idle"
        if self.time_label.text() != text:
            self.time_label.setText(text)
        if previous != state:
            self._refresh_record_look()
            self._restyle_time()
        recording = state in (STATE_RECORDING, STATE_FINISHING)
        label = "Stop" if recording else "Start"
        if self.record_button.text() != label:
            self.record_button.setText(label)
            self.record_button.setAccessibleName("Stop recording" if recording else "Start recording")
        enabled = bool(record_enabled) and state != STATE_FINISHING
        if self.record_button.isEnabled() != enabled:
            self.record_button.setEnabled(enabled)
        muted = muted or {}
        levels = levels or {}
        live = state != STATE_FINISHING
        for track, meter in (("mic", self.mic_meter), ("system", self.system_meter)):
            meter.set_level(levels.get(track, 0.0), bool(muted.get(track)), live)
        changed = False
        for track, button in (("mic", self.mute_mic_button), ("system", self.mute_system_button)):
            want_muted = bool(muted.get(track, False))
            if self._muted[track] != want_muted:
                self._muted[track] = want_muted
                changed = True
            if button.isChecked() != want_muted:
                button.blockSignals(True)
                button.setChecked(want_muted)
                button.blockSignals(False)
            button_enabled = bool((mute_enabled or {}).get(track, False)) and state == STATE_RECORDING
            if button.isEnabled() != button_enabled:
                button.setEnabled(button_enabled)
        if changed:
            self._refresh_mute_buttons()

    def update_header(self, name: str, people: str, types: Sequence[Tuple[str, str]], current_type: str) -> None:
        """The meeting name, the people-count text, and the note types (``(id, name)``) with the chosen id."""
        name = (name or "").strip()
        self.name_label.set_full_text(name or "New meeting", name or "Name it in the full window")
        if self.people_label.text() != people:
            self.people_label.setText(people)
        items = [(str(i), str(n)) for i, n in types]
        combo = self.note_type_combo
        if items != self._note_items:
            self._note_items = items
            combo.blockSignals(True)
            combo.clear()
            for type_id, type_name in items:
                combo.addItem(type_name, type_id)
            combo.blockSignals(False)
            combo.setVisible(len(items) >= 2)
        index = combo.findData(current_type)
        if index >= 0 and index != combo.currentIndex():
            combo.blockSignals(True)
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self._update_live_visibility()

    def update_info(self, **values: str) -> None:
        """The medium and full bar's row: keys are those of :data:`INFO_FIELDS`."""
        for key, label in self.info_values.items():
            text = str(values.get(key) or "-")
            if label.text() != text:
                label.setText(text)

    def update_transcript(self, items: Sequence[dict]) -> None:
        """Feed the live lines (``controller.partials()``): appends what is new and keeps the end in view."""
        items = list(items)
        if len(items) < self._line_count:
            self.transcript.clear()
            self._line_count = 0
        fresh = items[self._line_count :]
        if fresh:
            bar = self.transcript.verticalScrollBar()
            at_end = bar.value() >= bar.maximum() - 4
            for item in fresh:
                self._append_line(item)
            self._line_count = len(items)
            if at_end:
                bar.setValue(bar.maximum())
        text = ""
        if items:
            last = items[-1]
            text = f"{speaker_label(last)}\n{str(last.get('text') or '').strip()}"
        if text != self._live_text:
            self._live_text = text
            self._elide_live()
        self._update_live_visibility()

    def reset_transcript(self) -> None:
        self.transcript.clear()
        self._line_count = 0
        self._live_text = ""
        self.live_label.setText("")
        self._update_live_visibility()

    @property
    def transcript_line_count(self) -> int:
        return self._line_count

    def _append_line(self, item: dict) -> None:
        t = theme.tokens()
        you = item.get("track") == "mic"
        stamp_fmt, who_fmt, body_fmt = QTextCharFormat(), QTextCharFormat(), QTextCharFormat()
        stamp_fmt.setForeground(QColor(t["disabled"]))
        who_fmt.setFontWeight(QFont.DemiBold)
        who_fmt.setForeground(QColor(t["accent_text"] if you else t["text2"]))
        body_fmt.setForeground(QColor(t["accent_text"] if you else t["text"]))
        cursor = QTextCursor(self.transcript.document())
        cursor.movePosition(QTextCursor.End)
        if not self.transcript.document().isEmpty():
            cursor.insertBlock()
        spacing = QTextBlockFormat()
        spacing.setLineHeight(135, QTextBlockFormat.ProportionalHeight.value)
        spacing.setBottomMargin(5)
        cursor.setBlockFormat(spacing)
        cursor.insertText(stamp(item.get("start")) + "  ", stamp_fmt)
        cursor.insertText(speaker_label(item) + "  ", who_fmt)
        cursor.insertText(str(item.get("text") or "").strip(), body_fmt)

    def _elide_live(self) -> None:
        """The latest line, "Name: words", cut with an ellipsis to the room the live label has."""
        if not self._live_text:
            self.live_label.setText("")
            return
        who, _sep, words = self._live_text.partition("\n")
        metrics = self.live_label.fontMetrics()
        room = max(0, self.live_label.width() - metrics.horizontalAdvance(who + ": ") - 4)
        shown = metrics.elidedText(words, Qt.ElideRight, room)
        accent = theme.tokens()["accent_text"]
        html = f'<span style="color:{accent}; font-weight:600;">{escape(who)}:</span> {escape(shown)}'
        if self.live_label.text() != html:
            self.live_label.setText(html)

    def _sync_autoscroll_label(self) -> None:
        bar = self.transcript.verticalScrollBar()
        on = bar.value() >= bar.maximum() - 4
        text = "Auto-scroll on" if on else "Scrolled up; scroll to the end to follow again"
        if self.footer_scroll.text() != text:
            self.footer_scroll.setText(text)

    def _on_toggled(self, track: str, checked: bool) -> None:
        self.mute_requested.emit(track, bool(checked))

    def _on_type_activated(self, index: int) -> None:
        type_id = self.note_type_combo.itemData(index)
        if type_id:
            self.note_type_selected.emit(str(type_id))

    # -- the live line's room ------------------------------------------------------------

    def fixed_row_width(self) -> int:
        """Everything on the row except the live line, with its spacing and margins."""
        row = self._row_layout
        margins = row.contentsMargins()
        shown = []
        for i in range(row.count()):
            widget = row.itemAt(i).widget()
            if widget is not None and widget is not self.live_label and not widget.isHidden():
                shown.append(widget)
        total = sum(w.sizeHint().width() for w in shown)
        return total + row.spacing() * len(shown) + margins.left() + margins.right()

    def _update_live_visibility(self) -> None:
        # The taller bars show the whole transcript below, so the one-line preview is only for the single line.
        want = bool(self._live_text) and not self.body.isVisible() and live_visible(self.width(), self.fixed_row_width())
        if want == self.live_label.isHidden():
            self.live_label.setVisible(want)
        if want:
            self._elide_live()

    # -- docking and size ----------------------------------------------------------------

    def _connect_screens(self) -> None:
        app = QGuiApplication.instance()
        if app is None:
            return
        app.screenRemoved.connect(self._on_screens_changed)
        app.screenAdded.connect(self._on_screen_added)
        app.primaryScreenChanged.connect(self._on_screens_changed)
        for screen in app.screens():
            self._watch(screen)

    def _watch(self, screen) -> None:
        try:
            screen.availableGeometryChanged.connect(self._on_screens_changed)
            screen.geometryChanged.connect(self._on_screens_changed)
        except Exception:  # noqa: BLE001 - a screen going away mid-connect
            log.debug("could not watch a screen", exc_info=True)

    def _on_screen_added(self, screen) -> None:
        self._watch(screen)
        self._on_screens_changed()

    def _on_screens_changed(self, *_args) -> None:
        """A monitor was added, removed or resized: re-dock (to the primary screen if ours is gone)."""
        screens = QGuiApplication.screens()
        gone = self._screen is None or not any(self._screen is s for s in screens)
        if gone:
            self._screen = QGuiApplication.primaryScreen()
        if self.isVisible():
            self._apply_geometry(None if gone else self.x())

    def _available_geometry(self) -> QRect:
        """The docking area: the available geometry (taskbar excluded) of the screen we are on."""
        screen = self._screen or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1040)

    @property
    def screen_name(self) -> str:
        screen = self._screen or QGuiApplication.primaryScreen()
        return screen_key(screen) if screen is not None else ""

    def target_height(self, state: Optional[str] = None) -> int:
        return snap_heights(self._available_geometry().height())[clean_state(state or self._height_state)]

    def _apply_geometry(self, x: Optional[int] = None, height: Optional[int] = None) -> None:
        """Size the bar for the current screen and state, and dock it at ``x`` (centred when ``None``)."""
        area = self._available_geometry()
        width = bar_width(area.width())
        self._set_height(self.target_height() if height is None else int(height), width)
        px, py = dock_position(area, width, centred_x(width, area) if x is None else x)
        self.move(px, py)
        self._update_live_visibility()

    def _set_height(self, height: int, width: Optional[int] = None) -> None:
        width = self.width() if width is None else width
        self.setFixedSize(width, height)
        medium = snap_heights(self._available_geometry().height())[HEIGHT_MEDIUM]
        show_body = height > SINGLE_HEIGHT + 12
        if show_body != self.body.isVisible():
            self.body.setVisible(show_body)
        self.footer.setVisible(show_body and height > medium + 8)
        self._place_grip()
        self._update_live_visibility()

    def _place_grip(self) -> None:
        self.grip.setGeometry(0, self.height() - GRIP_HEIGHT, self.width(), GRIP_HEIGHT)
        self.grip.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._place_grip()
        self._update_live_visibility()

    def dock(self, screen=None, x: Optional[int] = None, state: Optional[str] = None) -> None:
        """Dock on ``screen`` (default: where we were, else the primary one) at ``x`` with a height state."""
        if screen is not None:
            self._screen = screen
        elif self._screen is None:
            self._screen = QGuiApplication.primaryScreen()
        if state is not None:
            self._height_state = clean_state(state)
        self._apply_geometry(x)

    def restore(self, state, screen_name, x) -> None:
        """Dock from what was remembered: its screen and x offset, else centred on the primary screen."""
        screens = QGuiApplication.screens()
        if not screens:
            self.dock(None, None, state)
            return
        primary = next((i for i, s in enumerate(screens) if s is QGuiApplication.primaryScreen()), 0)
        index, found = pick_screen([screen_key(s) for s in screens], primary, screen_name)
        self._screen = screens[index]
        self.dock(self._screen, x_on_screen(self._available_geometry(), x, found), state)

    def remembered(self) -> dict:
        """What to keep across restarts: the height state, the screen's name and the x offset on that screen."""
        area = self._available_geometry()
        return {"state": self._height_state, "screen": self.screen_name, "x": int(self.x() - area.left())}

    # -- the height grip -----------------------------------------------------------------

    def _on_grip_pressed(self, global_y: int) -> None:
        self._grip_start = (global_y, self.height())

    def _on_grip_dragged(self, global_y: int) -> None:
        if self._grip_start is None:
            return
        start_y, start_h = self._grip_start
        full = snap_heights(self._available_geometry().height())[HEIGHT_FULL]
        self._set_height(max(SINGLE_HEIGHT, min(full, start_h + (global_y - start_y))))

    def _on_grip_released(self, global_y: int) -> None:
        if self._grip_start is None:
            return
        self._grip_start = None
        self._height_state = snap_state(self.height(), self._available_geometry().height())
        self._set_height(self.target_height())
        self.layout_changed.emit(self.remembered())

    # -- painting and mouse (slide along the top edge) -----------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        t = theme.tokens()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor(t["border_strong"]), 1))
        painter.setBrush(QColor(t["raised"]))
        painter.drawRoundedRect(rect, CORNER_RADIUS, CORNER_RADIUS)
        painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().enterEvent(event)
        self.grip.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().leaveEvent(event)
        self.grip.update()

    def slide_to(self, global_x: int, global_y: int, offset: int = 0) -> None:
        """Slide so the pointer at (global_x, global_y) stays ``offset`` px from the bar's left: along the top edge of
        the screen under the pointer, clamped inside that screen's available area."""
        screen = QGuiApplication.screenAt(QPoint(int(global_x), int(global_y)))
        if screen is not None and screen is not self._screen:
            self._screen = screen
            self._apply_geometry(int(global_x) - offset)
            return
        px, py = dock_position(self._available_geometry(), self.width(), int(global_x) - offset)
        self.move(px, py)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.LeftButton:
            self._slide_dx = int(event.globalPosition().x()) - self.x()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._slide_dx is not None and event.buttons() & Qt.LeftButton:
            pos = event.globalPosition()
            self.slide_to(int(pos.x()), int(pos.y()), self._slide_dx)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._slide_dx is not None and event.button() == Qt.LeftButton:
            self._slide_dx = None
            self.layout_changed.emit(self.remembered())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.LeftButton:
            self._slide_dx = None
            self.expand_requested.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("Open the full window").triggered.connect(lambda _c=False: self.expand_requested.emit())
        return menu

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self.build_menu().exec(event.globalPos())

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.key() == Qt.Key_Escape:
            self.expand_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)
