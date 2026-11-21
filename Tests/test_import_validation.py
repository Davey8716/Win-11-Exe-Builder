import pytest

from exe_builder.build.import_validation import validate_import_sources


@pytest.mark.parametrize("builder,field,kind", [
    ("python", "interpreter", "file"), ("python", "script", "file"),
    ("python", "icon", "file"),
    ("installer", "files_page.executable_input", "file"),
    ("installer", "compiler_page.icon_input", "file"),
    ("installer", "documentation_page.license_input", "file"),
    ("installer", "documentation_page.before_input", "file"),
    ("installer", "documentation_page.after_input", "file"),
    ("installer", "file", "file"), ("installer", "folder", "folder"),
])
@pytest.mark.parametrize("problem", ["missing", "wrong_type"])
def test_invalid_source_reports_configuration_field_and_path(tmp_path, builder, field, kind, problem):
    source = tmp_path / "source.exe"
    source.touch()
    if builder == "python":
        setup = dict(name="Test", interpreter=str(source), script=str(source), icon="",
                     output=str(tmp_path / "future-output"))
        settings = setup
    else:
        settings = {key: "" for key in (
            "compiler_page.icon_input", "documentation_page.license_input",
            "documentation_page.before_input", "documentation_page.after_input")}
        settings.update({"files_page.executable_input": str(source), "files": [],
                         "folder_page.custom_input": str(tmp_path / "future-install")})
        setup = dict(name="Test", settings=settings)
    validate_import_sources(builder, setup)
    invalid = tmp_path / "invalid-source"
    if problem == "wrong_type":
        invalid.touch() if kind == "folder" else invalid.mkdir()
    if field in ("file", "folder"):
        settings["files"] = [[field, str(invalid)]]
    else:
        settings[field] = str(invalid)
    with pytest.raises(ValueError) as error:
        validate_import_sources(builder, setup)
    assert "Test" in str(error.value)
    assert str(invalid) in str(error.value)
    assert ("files[0]" if field in ("file", "folder") else field) in str(error.value)
