import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Sequence

from PySide6.QtCore import QByteArray, QDateTime, QSettings, QTimer
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


@dataclass
class Display:
    name: str
    is_primary: bool
    is_internal: bool
    geometry: str | None = None
    modes: dict[str, list[str]] = field(default_factory=dict)
    current_mode: str | None = None
    current_rate: str | None = None


class ScreenPilot(QWidget):
    AUTO_VALUE = ""
    EXTEND_DIRECTIONS: tuple[tuple[str, str], ...] = (
        ("Right Of", "--right-of"),
        ("Left Of", "--left-of"),
        ("Above", "--above"),
        ("Below", "--below"),
    )
    REFRESH_TOKEN_RE = re.compile(r"^(\d+(?:\.\d+)?)([^0-9].*)?$")

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("ScreenPilot")
        self.settings = QSettings("ScreenPilot", "ScreenPilot")
        self.displays: list[Display] = []
        self.shortcuts: list[QShortcut] = []
        self.preferences_save_timer = QTimer(self)
        self.preferences_save_timer.setSingleShot(True)
        self.preferences_save_timer.setInterval(300)
        self.preferences_save_timer.timeout.connect(self._write_preferences)

        self.session_type = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
        self.wlr_randr_available = shutil.which("wlr-randr") is not None
        self._load_persisted_preferences()

        self.info_label = QLabel("Detecting displays...")
        self.session_label = QLabel("")
        self.status_label = QLabel("Status: waiting for display query.")

        self.output_combo = QComboBox()
        self.output_combo.setToolTip("Target output for Selected Screen Only")
        self.resolution_combo = QComboBox()
        self.resolution_combo.setToolTip("Optional resolution for the selected output")
        self.refresh_combo = QComboBox()
        self.refresh_combo.setToolTip("Optional refresh rate for the selected output")
        self.resolution_combo.addItem("Auto", self.AUTO_VALUE)
        self.refresh_combo.addItem("Auto", self.AUTO_VALUE)

        self.extend_position_combo = QComboBox()
        self.extend_position_combo.setToolTip("Direction used when arranging extended displays")
        for label, flag in self.EXTEND_DIRECTIONS:
            self.extend_position_combo.addItem(label, flag)

        self.extend_anchor_combo = QComboBox()
        self.extend_anchor_combo.setToolTip("Display used as the first output in Extend mode")

        self.pc_only_btn = QPushButton("1. PC Screen Only")
        self.duplicate_btn = QPushButton("2. Duplicate")
        self.extend_btn = QPushButton("3. Extend")
        self.second_only_btn = QPushButton("4. Second Screen Only")
        self.selected_only_btn = QPushButton("5. Selected Screen Only")
        self.refresh_btn = QPushButton("Refresh Displays")

        self.pc_only_btn.setToolTip("Ctrl+1")
        self.duplicate_btn.setToolTip("Ctrl+2")
        self.extend_btn.setToolTip("Ctrl+3")
        self.second_only_btn.setToolTip(
            "Ctrl+4\nSelected external becomes primary; additional externals are chained by Extend settings."
        )
        self.selected_only_btn.setToolTip("Ctrl+5")
        self.refresh_btn.setToolTip("Ctrl+R")

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setPlaceholderText("Action logs will appear here...")

        self._build_ui()
        self._connect_signals()
        self._bind_shortcuts()
        self._restore_window_geometry()
        self._set_combo_to_data(self.extend_position_combo, self.pending_extend_direction)
        self._update_session_hint()
        self.refresh_displays()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout()
        root_layout.addWidget(QLabel("ScreenPilot - Linux Display Mode Controller"))
        root_layout.addWidget(self.info_label)
        root_layout.addWidget(self.session_label)

        modes_group = QGroupBox("Display Modes")
        modes_layout = QGridLayout()
        modes_layout.addWidget(self.pc_only_btn, 0, 0)
        modes_layout.addWidget(self.duplicate_btn, 0, 1)
        modes_layout.addWidget(self.extend_btn, 1, 0)
        modes_layout.addWidget(self.second_only_btn, 1, 1)

        extend_options_layout = QHBoxLayout()
        extend_options_layout.addWidget(QLabel("Direction:"))
        extend_options_layout.addWidget(self.extend_position_combo)
        extend_options_layout.addWidget(QLabel("Anchor:"))
        extend_options_layout.addWidget(self.extend_anchor_combo)
        modes_layout.addLayout(extend_options_layout, 2, 0, 1, 2)

        selected_options_layout = QHBoxLayout()
        selected_options_layout.addWidget(self.output_combo, 2)
        selected_options_layout.addWidget(self.resolution_combo, 1)
        selected_options_layout.addWidget(self.refresh_combo, 1)
        modes_layout.addWidget(self.selected_only_btn, 3, 0)
        modes_layout.addLayout(selected_options_layout, 3, 1)
        modes_layout.addWidget(self.refresh_btn, 4, 0, 1, 2)
        modes_group.setLayout(modes_layout)

        root_layout.addWidget(modes_group)
        root_layout.addWidget(self.log_box)
        root_layout.addWidget(self.status_label)
        self.setLayout(root_layout)

    def _connect_signals(self) -> None:
        self.pc_only_btn.clicked.connect(self.set_pc_screen_only)
        self.duplicate_btn.clicked.connect(self.set_duplicate)
        self.extend_btn.clicked.connect(self.set_extend)
        self.second_only_btn.clicked.connect(self.set_second_screen_only)
        self.selected_only_btn.clicked.connect(self.set_selected_screen_only)
        self.refresh_btn.clicked.connect(self.refresh_displays)

        self.output_combo.currentTextChanged.connect(self._on_target_output_changed)
        self.resolution_combo.currentIndexChanged.connect(self._on_resolution_changed)
        self.refresh_combo.currentIndexChanged.connect(self._save_preferences)
        self.extend_position_combo.currentIndexChanged.connect(self._save_preferences)
        self.extend_anchor_combo.currentIndexChanged.connect(self._save_preferences)

    def _bind_shortcuts(self) -> None:
        shortcut_map = (
            ("Ctrl+1", self.set_pc_screen_only),
            ("Ctrl+2", self.set_duplicate),
            ("Ctrl+3", self.set_extend),
            ("Ctrl+4", self.set_second_screen_only),
            ("Ctrl+5", self.set_selected_screen_only),
            ("Ctrl+R", self.refresh_displays),
        )
        for key_sequence, callback in shortcut_map:
            shortcut = QShortcut(QKeySequence(key_sequence), self)
            shortcut.activated.connect(callback)
            self.shortcuts.append(shortcut)

    def _load_persisted_preferences(self) -> None:
        self.pending_selected_output = str(self.settings.value("selected_output", ""))
        self.pending_selected_resolution = str(self.settings.value("selected_resolution", ""))
        self.pending_selected_refresh = str(self.settings.value("selected_refresh", ""))
        self.pending_extend_direction = str(self.settings.value("extend_direction", "--right-of"))
        self.pending_extend_anchor = str(self.settings.value("extend_anchor", ""))

    def _restore_window_geometry(self) -> None:
        self.resize(900, 560)
        geometry = self.settings.value("window_geometry")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        elif isinstance(geometry, (bytes, bytearray)):
            self.restoreGeometry(QByteArray(bytes(geometry)))

    def _update_session_hint(self) -> None:
        if self.session_type == "wayland":
            if self.wlr_randr_available:
                self.session_label.setText(
                    "Session: Wayland. xrandr can fail here; wlroots compositors can use wlr-randr."
                )
            else:
                self.session_label.setText(
                    "Session: Wayland. xrandr can fail here; install wlr-randr (wlroots) or use X11."
                )
        elif self.session_type:
            self.session_label.setText(f"Session: {self.session_type}")
        else:
            self.session_label.setText("Session: unknown")

    def log(self, message: str) -> None:
        timestamp = QDateTime.currentDateTime().toString("HH:mm:ss")
        self.log_box.append(f"[{timestamp}] {message}")

    def refresh_displays(self) -> None:
        if shutil.which("xrandr") is None:
            if self.session_type == "wayland":
                message = (
                    "xrandr not found. In Wayland sessions use compositor tools (for example wlr-randr), "
                    "or log into an X11 session and install x11-xserver-utils."
                )
            else:
                message = "xrandr not found. Install it with: sudo apt install x11-xserver-utils"
            self.info_label.setText(message)
            self._clear_display_combos()
            self._set_buttons_enabled(False)
            self._update_status_label()
            return

        try:
            self.displays = self.query_displays()
        except RuntimeError as exc:
            self.info_label.setText("Could not detect displays.")
            self.log(str(exc))
            if self.session_type == "wayland":
                self.log("Wayland note: if xrandr fails, use compositor-native tools or an X11 session.")
            self._clear_display_combos()
            self._set_buttons_enabled(False)
            self._update_status_label()
            return

        if not self.displays:
            self.info_label.setText("No connected displays found.")
            self._clear_display_combos()
            self._set_buttons_enabled(False)
            self._update_status_label()
            return

        self.info_label.setText("Connected: " + ", ".join(display.name for display in self.displays))
        self._populate_display_combos(self.displays)
        self._set_buttons_enabled(True)
        self._update_status_label()
        self.log("Displays refreshed successfully.")

    def _clear_display_combos(self) -> None:
        self.output_combo.clear()
        self.extend_anchor_combo.clear()
        self.resolution_combo.clear()
        self.refresh_combo.clear()
        self.resolution_combo.addItem("Auto", self.AUTO_VALUE)
        self.refresh_combo.addItem("Auto", self.AUTO_VALUE)

    def _populate_display_combos(self, displays: Sequence[Display]) -> None:
        self.output_combo.blockSignals(True)
        self.extend_anchor_combo.blockSignals(True)
        self.output_combo.clear()
        self.extend_anchor_combo.clear()
        for display in displays:
            self.output_combo.addItem(display.name)
            self.extend_anchor_combo.addItem(display.name)
        self.output_combo.blockSignals(False)
        self.extend_anchor_combo.blockSignals(False)

        self._set_combo_to_text(self.output_combo, self.pending_selected_output)
        internal = self._internal_display()
        default_anchor = internal.name if internal else ""
        anchor_preference = self.pending_extend_anchor.strip()
        if anchor_preference:
            anchor_index = self.extend_anchor_combo.findText(anchor_preference)
            if anchor_index >= 0:
                self.extend_anchor_combo.setCurrentIndex(anchor_index)
            elif default_anchor:
                self._set_combo_to_text(self.extend_anchor_combo, default_anchor)
                self.log(
                    f"Saved anchor '{anchor_preference}' is unavailable; using '{default_anchor}' instead."
                )
        else:
            self._set_combo_to_text(self.extend_anchor_combo, default_anchor)
        self._update_resolution_options(
            preferred_mode=self.pending_selected_resolution,
            preferred_rate=self.pending_selected_refresh,
        )
        self.pending_selected_output = ""
        self.pending_selected_resolution = ""
        self.pending_selected_refresh = ""
        self.pending_extend_anchor = ""

    def _set_buttons_enabled(self, is_enabled: bool) -> None:
        self.pc_only_btn.setEnabled(is_enabled)
        self.duplicate_btn.setEnabled(is_enabled)
        self.extend_btn.setEnabled(is_enabled)
        self.second_only_btn.setEnabled(is_enabled)
        self.selected_only_btn.setEnabled(is_enabled)

    def query_displays(self) -> list[Display]:
        process = subprocess.run(
            ["xrandr", "--query"],
            capture_output=True,
            text=True,
            check=False,
        )
        if process.returncode != 0:
            stderr = process.stderr.strip() or "Unknown xrandr error."
            raise RuntimeError(f"xrandr --query failed: {stderr}")

        displays: list[Display] = []
        lines = process.stdout.splitlines()
        index = 0
        while index < len(lines):
            line = lines[index]
            if " connected" not in line:
                index += 1
                continue

            name = line.split()[0]
            is_primary = " primary " in f" {line} "
            is_internal = bool(re.match(r"^(eDP|LVDS|DSI|MIPI)", name))
            geometry_match = re.search(r"(\d+x\d+\+\d+\+\d+)", line)
            display = Display(
                name=name,
                is_primary=is_primary,
                is_internal=is_internal,
                geometry=geometry_match.group(1) if geometry_match else None,
            )

            index += 1
            while index < len(lines):
                mode_line = lines[index]
                if mode_line and not mode_line[0].isspace():
                    break

                mode_match = re.match(r"^\s+(\d+x\d+)\s+(.+)$", mode_line)
                if mode_match:
                    resolution = mode_match.group(1)
                    rate_tokens = mode_match.group(2).split()
                    rates: list[str] = []
                    malformed_tokens: list[str] = []
                    for token in rate_tokens:
                        parsed = self._parse_refresh_token(token)
                        if parsed is None:
                            malformed_tokens.append(token)
                            continue
                        rate_value, is_current = parsed
                        if rate_value not in rates:
                            rates.append(rate_value)
                        if is_current:
                            display.current_mode = resolution
                            display.current_rate = rate_value
                    if rates:
                        display.modes[resolution] = rates
                    if malformed_tokens:
                        self.log(
                            f"Display {display.name}: ignored malformed refresh tokens for {resolution}: "
                            + ", ".join(malformed_tokens)
                        )
                index += 1

            displays.append(display)

        return displays

    def _internal_display(self) -> Display | None:
        for display in self.displays:
            if display.is_internal:
                return display
        for display in self.displays:
            if display.is_primary:
                return display
        return self.displays[0] if self.displays else None

    def _external_displays(self, internal: Display | None) -> list[Display]:
        if internal is None:
            return []
        return [display for display in self.displays if display.name != internal.name]

    def _selected_display(self) -> Display | None:
        selected_name = self.output_combo.currentText().strip()
        if not selected_name:
            return None
        for display in self.displays:
            if display.name == selected_name:
                return display
        return None

    def _display_by_name(self, name: str) -> Display | None:
        for display in self.displays:
            if display.name == name:
                return display
        return None

    def _parse_refresh_token(self, token: str) -> tuple[str, bool] | None:
        cleaned = token.strip()
        match = self.REFRESH_TOKEN_RE.match(cleaned)
        if not match:
            return None

        rate_value = match.group(1)
        flags = match.group(2) or ""
        is_current = "*" in flags
        return rate_value, is_current

    def _selected_mode_and_rate(self) -> tuple[str, str]:
        mode = str(self.resolution_combo.currentData() or "")
        rate = str(self.refresh_combo.currentData() or "")
        return mode, rate

    def _set_combo_to_text(self, combo: QComboBox, value: str) -> None:
        if not value:
            return
        index = combo.findText(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _set_combo_to_data(self, combo: QComboBox, value: str) -> None:
        if not value:
            return
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _on_target_output_changed(self, _text: str) -> None:
        self._update_resolution_options()
        self._save_preferences()
        self._update_status_label()

    def _on_resolution_changed(self, _index: int) -> None:
        self._update_refresh_options()
        self._save_preferences()

    def _update_resolution_options(self, preferred_mode: str = "", preferred_rate: str = "") -> None:
        selected = self._selected_display()
        current_mode = str(self.resolution_combo.currentData() or "")
        mode_to_select = preferred_mode or current_mode

        self.resolution_combo.blockSignals(True)
        self.resolution_combo.clear()
        self.resolution_combo.addItem("Auto", self.AUTO_VALUE)
        if selected:
            for mode in selected.modes:
                self.resolution_combo.addItem(mode, mode)
            if not mode_to_select and selected.current_mode:
                mode_to_select = selected.current_mode
            if mode_to_select:
                self._set_combo_to_data(self.resolution_combo, mode_to_select)
        self.resolution_combo.blockSignals(False)
        self._update_refresh_options(preferred_rate=preferred_rate)

    def _update_refresh_options(self, preferred_rate: str = "") -> None:
        selected = self._selected_display()
        selected_mode = str(self.resolution_combo.currentData() or "")
        current_rate = str(self.refresh_combo.currentData() or "")
        rate_to_select = preferred_rate or current_rate

        rates: list[str] = []
        if selected:
            if selected_mode:
                rates = selected.modes.get(selected_mode, [])
            elif selected.current_mode:
                rates = selected.modes.get(selected.current_mode, [])
            if not rate_to_select and selected.current_rate:
                rate_to_select = selected.current_rate

        self.refresh_combo.blockSignals(True)
        self.refresh_combo.clear()
        self.refresh_combo.addItem("Auto", self.AUTO_VALUE)
        for rate in rates:
            self.refresh_combo.addItem(rate, rate)
        if rate_to_select:
            self._set_combo_to_data(self.refresh_combo, rate_to_select)
        self.refresh_combo.blockSignals(False)

    def _append_enable_output_args(
        self,
        args: list[str],
        output_name: str,
        *,
        is_primary: bool = False,
        relation_flag: str | None = None,
        reference_name: str | None = None,
        use_selected_mode: bool = False,
    ) -> None:
        """
        Add xrandr arguments that enable one output.

        When use_selected_mode is True, the mode/rate chosen in the UI is applied only if
        this output matches the currently selected target output in the combo box.
        """
        args.extend(["--output", output_name])

        mode = ""
        rate = ""
        selected_name = self.output_combo.currentText().strip()
        if use_selected_mode and selected_name == output_name:
            mode, rate = self._selected_mode_and_rate()
            selected_display = self._display_by_name(output_name)
            if selected_display is not None and mode:
                available_rates = selected_display.modes.get(mode)
                if available_rates is None:
                    self.log(
                        f"Selection warning: {selected_display.name} does not expose mode '{mode}'. Using auto."
                    )
                    mode = ""
                    rate = ""
                elif rate and rate not in available_rates:
                    self.log(
                        f"Selection warning: {selected_display.name} {mode} does not expose {rate} Hz. "
                        "Using selected mode only."
                    )
                    rate = ""

        if mode:
            args.extend(["--mode", mode])
            if rate:
                args.extend(["--rate", rate])
        else:
            args.append("--auto")

        if is_primary:
            args.append("--primary")
        if relation_flag and reference_name:
            args.extend([relation_flag, reference_name])

    def _apply_xrandr(self, args: Sequence[str], mode_name: str) -> None:
        process = subprocess.run(list(args), capture_output=True, text=True, check=False)
        if process.returncode != 0:
            error_text = process.stderr.strip() or "Unknown xrandr error."
            self.log(f"{mode_name} failed: {error_text}")
            if self.session_type == "wayland":
                self.log("Wayland note: this compositor may block xrandr. Try X11 or compositor-native tools.")
            QMessageBox.critical(self, "ScreenPilot", f"{mode_name} failed.\n\n{error_text}")
            return

        self.settings.setValue("last_mode", mode_name)
        self.log(f"{mode_name} applied.")
        self.refresh_displays()

    def _build_extend_order(self, displays: Sequence[Display], anchor_name: str) -> list[Display]:
        if not displays:
            return []
        anchor_lookup = {display.name: display for display in displays}
        anchor = anchor_lookup.get(anchor_name)
        if anchor is None:
            internal = self._internal_display()
            anchor = internal if internal is not None else displays[0]
        return [anchor] + [display for display in displays if display.name != anchor.name]

    def _relation_flag(self) -> str:
        return str(self.extend_position_combo.currentData() or "--right-of")

    def _update_status_label(self) -> None:
        if not self.displays:
            self.status_label.setText("Status: no connected displays.")
            return

        active_segments: list[str] = []
        for display in self.displays:
            if display.geometry:
                active_segments.append(f"{display.name} ({display.geometry})")
        if not active_segments:
            active_segments = [display.name for display in self.displays]

        last_mode = str(self.settings.value("last_mode", "none"))
        self.status_label.setText(
            f"Status: {', '.join(active_segments)} | Last mode: {last_mode}"
        )

    def _save_preferences(self, *_args: object) -> None:
        self.preferences_save_timer.start()

    def _write_preferences(self) -> None:
        self.settings.setValue("selected_output", self.output_combo.currentText().strip())
        self.settings.setValue("selected_resolution", str(self.resolution_combo.currentData() or ""))
        self.settings.setValue("selected_refresh", str(self.refresh_combo.currentData() or ""))
        self.settings.setValue("extend_direction", str(self.extend_position_combo.currentData() or ""))
        self.settings.setValue("extend_anchor", self.extend_anchor_combo.currentText().strip())

    def set_pc_screen_only(self) -> None:
        internal = self._internal_display()
        if internal is None:
            self.log("PC Screen Only failed: no displays detected.")
            return

        args = ["xrandr"]
        self._append_enable_output_args(args, internal.name, is_primary=True)
        for display in self.displays:
            if display.name != internal.name:
                args.extend(["--output", display.name, "--off"])

        self._apply_xrandr(args, "PC Screen Only")

    def set_duplicate(self) -> None:
        internal = self._internal_display()
        if internal is None:
            self.log("Duplicate failed: no displays detected.")
            return

        externals = self._external_displays(internal)
        if not externals:
            self.log("Duplicate skipped: no second display connected.")
            QMessageBox.information(self, "ScreenPilot", "No external display connected.")
            return

        args = ["xrandr"]
        self._append_enable_output_args(args, internal.name, is_primary=True, use_selected_mode=True)
        for external in externals:
            args.extend(["--output", external.name, "--auto", "--same-as", internal.name])

        self._apply_xrandr(args, "Duplicate")

    def set_extend(self) -> None:
        if len(self.displays) < 2:
            self.log("Extend skipped: no second display connected.")
            QMessageBox.information(self, "ScreenPilot", "No external display connected.")
            return

        ordered_displays = self._build_extend_order(
            self.displays,
            self.extend_anchor_combo.currentText().strip(),
        )
        if not ordered_displays:
            self.log("Extend failed: no displays detected.")
            return

        relation_flag = self._relation_flag()
        args = ["xrandr"]
        first_display = ordered_displays[0]
        self._append_enable_output_args(args, first_display.name, is_primary=True, use_selected_mode=True)

        previous_name = first_display.name
        for display in ordered_displays[1:]:
            self._append_enable_output_args(
                args,
                display.name,
                relation_flag=relation_flag,
                reference_name=previous_name,
                use_selected_mode=True,
            )
            previous_name = display.name

        self._apply_xrandr(args, "Extend")

    def set_second_screen_only(self) -> None:
        internal = self._internal_display()
        if internal is None:
            self.log("Second Screen Only failed: no displays detected.")
            return

        externals = self._external_displays(internal)
        if not externals:
            self.log("Second Screen Only skipped: no second display connected.")
            QMessageBox.information(self, "ScreenPilot", "No external display connected.")
            return

        selected_external_name = self.output_combo.currentText().strip()
        external_lookup = {display.name: display for display in externals}
        primary_external = external_lookup.get(selected_external_name, externals[0])

        args = ["xrandr", "--output", internal.name, "--off"]
        self._append_enable_output_args(args, primary_external.name, is_primary=True, use_selected_mode=True)

        relation_flag = self._relation_flag()
        previous_name = primary_external.name
        for display in externals:
            if display.name == primary_external.name:
                continue
            self._append_enable_output_args(
                args,
                display.name,
                relation_flag=relation_flag,
                reference_name=previous_name,
                use_selected_mode=True,
            )
            previous_name = display.name

        self._apply_xrandr(args, "Second Screen Only")

    def set_selected_screen_only(self) -> None:
        selected_name = self.output_combo.currentText().strip()
        if not selected_name:
            self.log("Selected Screen Only failed: no target selected.")
            return

        args = ["xrandr"]
        for display in self.displays:
            if display.name == selected_name:
                self._append_enable_output_args(
                    args,
                    display.name,
                    is_primary=True,
                    use_selected_mode=True,
                )
            else:
                args.extend(["--output", display.name, "--off"])

        self._apply_xrandr(args, "Selected Screen Only")

    def closeEvent(self, event: QCloseEvent) -> None:
        self.settings.setValue("window_geometry", self.saveGeometry())
        self._write_preferences()
        super().closeEvent(event)


def main() -> None:
    app = QApplication(sys.argv)
    window = ScreenPilot()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
