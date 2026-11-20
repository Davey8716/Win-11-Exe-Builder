import pytest
from types import SimpleNamespace
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton, QTextEdit

from exe_builder.ui.styles import (
    BUILD_OPTIONS_DIALOG_STYLE,
    Colors,
    apply_build_mode_button_state,
    build_mode_button_font,
    qcolor_name,
    segmented_build_mode_button_style,
    title_frame_minimum_width,
)
import exe_builder.ui.styles as styles


def test_dropdown_editor_and_popup_use_the_same_point_size():
    QApplication.instance() or QApplication([])
    combo = QComboBox()
    combo.setEditable(True)
    combo.setStyleSheet(styles.COMBO_BOX_STYLE)
    combo.lineEdit().setStyleSheet(styles.COMBO_BOX_LINE_EDIT_STYLE)
    for widget in (combo, combo.lineEdit(), combo.view()):
        widget.ensurePolished()
        assert widget.font().family() == "Rubik"
        assert widget.font().pointSizeF() == 12


@pytest.mark.parametrize("style", [
    styles.SCRIPT_PICKER_LABEL_STYLE,
    styles.TOOLTIP_STYLE,
])
def test_dialog_and_tooltip_copy_use_form_body_point_size(style):
    QApplication.instance() or QApplication([])
    label = QLabel("Application settings")
    label.setStyleSheet(style)
    label.ensurePolished()
    assert label.font().family() == "Rubik"
    assert label.font().pointSizeF() == 11


@pytest.mark.parametrize("method", ["_tick_eta", "update_eta_loop"])
def test_build_timer_preserves_status_typography(monkeypatch, method):
    from exe_builder.controllers import build_controller

    QApplication.instance() or QApplication([])
    status = QTextEdit()
    status.setFont(QFont("Rubik", 12, QFont.Bold))
    original = QFont(status.font())
    app = SimpleNamespace(
        _eta_running=True, building=True, build_start_time=0,
        last_build_seconds=30, status_label=status,
        set_status=status.setPlainText,
    )
    controller = build_controller.BuildController(app)
    monkeypatch.setattr(build_controller.QTimer, "singleShot", lambda *_args: None)
    getattr(controller, method)()
    assert status.font() == original
    assert "Building..." in status.toPlainText()


def test_build_mode_buttons_use_compact_navigation_typography():
    QApplication.instance() or QApplication([])

    for button in (QPushButton("Python"), QPushButton("C# .NET")):
        button.setFont(build_mode_button_font())
        font = button.font()
        assert font.family() == "Rubik"
        assert font.pointSize() == 10
        assert font.weight() == styles.QFont.DemiBold


def test_active_build_mode_button_is_blue_and_both_modes_are_available():
    QApplication.instance() or QApplication([])
    python_button = QPushButton("Python")
    dotnet_button = QPushButton("C# .NET")
    python_button.setCheckable(True)
    dotnet_button.setCheckable(True)

    apply_build_mode_button_state(python_button, dotnet_button, "python")
    assert python_button.isChecked()
    assert python_button.isEnabled()
    assert python_button.styleSheet() == segmented_build_mode_button_style(True)
    assert not dotnet_button.isChecked()
    assert dotnet_button.isEnabled()
    assert dotnet_button.styleSheet() == segmented_build_mode_button_style(False)

    apply_build_mode_button_state(python_button, dotnet_button, "dotnet")
    assert not python_button.isChecked()
    assert python_button.isEnabled()
    assert python_button.styleSheet() == segmented_build_mode_button_style(False)
    assert dotnet_button.isChecked()
    assert dotnet_button.isEnabled()
    assert dotnet_button.styleSheet() == segmented_build_mode_button_style(True)


@pytest.mark.parametrize("mode", ("python", "dotnet"))
def test_both_build_mode_buttons_are_greyed_while_building(mode):
    QApplication.instance() or QApplication([])
    python_button = QPushButton("Python")
    dotnet_button = QPushButton("C# .NET")
    python_button.setCheckable(True)
    dotnet_button.setCheckable(True)

    apply_build_mode_button_state(python_button, dotnet_button, mode, building=True)

    assert python_button.isChecked() is (mode == "python")
    assert dotnet_button.isChecked() is (mode == "dotnet")
    for button in (python_button, dotnet_button):
        assert not button.isEnabled()
        assert button.styleSheet() == segmented_build_mode_button_style(
            button.isChecked(), disabled=True
        )


def test_title_frame_width_reserves_text_margins_and_balanced_controls():
    assert title_frame_minimum_width(320, 34, 10) == 414


def test_build_options_dialog_has_white_enabled_text_and_blue_close_button():
    assert "QDialog QCheckBox {" in BUILD_OPTIONS_DIALOG_STYLE
    assert f"color: {qcolor_name(Colors.TEXT_LIGHT)};" in BUILD_OPTIONS_DIALOG_STYLE
    assert "QDialog QCheckBox:disabled" in BUILD_OPTIONS_DIALOG_STYLE
    assert f"color: {qcolor_name(Colors.BUILD_DISABLED_TEXT)};" in BUILD_OPTIONS_DIALOG_STYLE
    assert "QDialogButtonBox QPushButton" in BUILD_OPTIONS_DIALOG_STYLE
    assert f"background-color: {qcolor_name(Colors.TITLE_BG)};" in BUILD_OPTIONS_DIALOG_STYLE


def test_build_options_native_title_style_uses_panel_blue(monkeypatch):
    calls = []
    dialog = object()
    monkeypatch.setattr(
        styles,
        "apply_native_title_bar_style",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    styles.apply_build_options_title_bar_style(dialog)

    assert calls == [((dialog,), {"caption": Colors.PANEL_BG, "border": Colors.PANEL_BG})]
