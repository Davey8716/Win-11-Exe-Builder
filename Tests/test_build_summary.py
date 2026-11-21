from html import escape

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from exe_builder.ui.build_summary import BuildSummary, SummaryPathRow
from exe_builder.ui.clickable_path_label import ClickablePathLabel


@pytest.fixture
def summary():
    app = QApplication.instance() or QApplication([])
    widget = BuildSummary()
    widget.resize(600, 200)
    widget.show()
    yield widget
    widget.close()
    widget.deleteLater()
    app.processEvents()


def test_summary_clicks_use_raw_targets_and_ignore_right_click(summary, tmp_path):
    file = tmp_path / "Long folder & unicode ü"
    file.mkdir()
    path = file / "data & notes.txt"
    path.write_text("data")
    sections = [("Files", [SummaryPathRow("File: " + escape(str(path)) + " (inactive)", path),
                           SummaryPathRow("Folder: " + escape(str(file)), file),
                           "Website: https://example.com/path"])]
    summary.set_sections(sections, "Review")
    activated = []
    summary.pathActivated.connect(activated.append)
    for _, value in summary.rows[:2]:
        assert isinstance(value, ClickablePathLabel)
        QTest.mouseClick(value, Qt.RightButton)
        assert activated == []
    for _, value in summary.rows[:2]:
        QTest.mouseClick(value, Qt.LeftButton)
    assert activated == [str(path), str(file)]
    assert not isinstance(summary.rows[2][1], ClickablePathLabel)


def test_summary_refreshes_availability_without_rebuilding(summary, tmp_path):
    path = tmp_path / "future.exe"
    sections = [("", [SummaryPathRow("Output: future.exe", path)])]
    summary.set_sections(sections, "Output")
    value = summary.rows[0][1]
    activated = []
    summary.pathActivated.connect(activated.append)
    assert value.cursor().shape() == Qt.ArrowCursor
    QTest.mouseClick(value, Qt.LeftButton)
    assert not activated
    path.write_bytes(b"MZ")
    summary.set_sections(sections, "Output")
    assert summary.rows[0][1] is value
    assert value.cursor().shape() == Qt.PointingHandCursor
    QTest.mouseClick(value, Qt.LeftButton)
    assert activated == [str(path)]
    path.unlink()
    summary.set_sections(sections, "Output")
    assert value.cursor().shape() == Qt.ArrowCursor
    QTest.mouseClick(value, Qt.LeftButton)
    assert activated == [str(path)]


def test_summary_same_wording_can_change_target(summary, tmp_path):
    first, second = tmp_path / "first.exe", tmp_path / "second.exe"
    summary.set_sections([("", [SummaryPathRow("Filename: setup.exe", first)])], "Filename")
    summary.set_sections([("", [SummaryPathRow("Filename: setup.exe", second)])], "Filename")
    assert summary.rows[0][1].path() == str(second)


@pytest.mark.parametrize("target", ["", "My App", r"C:\Users\<username>\Programs\App"])
def test_summary_placeholders_and_relative_names_are_inactive(summary, target):
    summary.set_sections([("", [SummaryPathRow("Path: Not specified", target)])], "Missing")
    assert summary.rows[0][1].path() == ""
    assert summary.rows[0][1].cursor().shape() == Qt.ArrowCursor


@pytest.mark.parametrize("location,mode,base", [(0, "admin", "ProgramFiles"),
    (0, "lowest", "LOCALAPPDATA"), (1, "admin", "LOCALAPPDATA"), (2, "admin", "custom")])
def test_installer_folder_names_use_resolved_destinations(tmp_path, monkeypatch, location, mode, base):
    from exe_builder.installer.setup_config import SetupConfig
    from exe_builder.installer.summary_paths import installation_folder, start_menu_folder

    for name in ("ProgramFiles", "LOCALAPPDATA", "ProgramData", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    config = SetupConfig(name="App", version="1", executable="", folder="App folder",
        location=location, mode=mode, custom_location=str(tmp_path / "custom"),
        shortcuts={"folder": "Menu folder", "no_folder": False})
    expected = tmp_path / base
    if base == "LOCALAPPDATA":
        expected /= "Programs"
    assert installation_folder(config) == str(expected / "App folder")
    menu_base = "ProgramData" if mode == "admin" else "APPDATA"
    assert start_menu_folder(config) == str(tmp_path / menu_base / "Microsoft/Windows/Start Menu/Programs/Menu folder")
    config.shortcuts["no_folder"] = True
    assert start_menu_folder(config) == ""
