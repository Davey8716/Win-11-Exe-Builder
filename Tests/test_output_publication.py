from pathlib import Path

import pytest

from exe_builder.build.output_publication import OutputPublication, project_data_snapshot


def prepare(tmp_path):
    target = tmp_path / "App"
    target.mkdir()
    (target / "App.exe").write_bytes(b"old")
    (target / "old.dll").write_bytes(b"old dependency")
    publication = OutputPublication.create(target)
    publication.staged.mkdir()
    (publication.staged / "App.exe").write_bytes(b"new")
    return publication


def test_success_replaces_complete_directory_without_stale_dependencies(tmp_path):
    publication = prepare(tmp_path)
    assert (publication.target / "App.exe").read_bytes() == b"old"
    publication.publish()
    assert (publication.target / "App.exe").read_bytes() == b"new"
    assert not (publication.target / "old.dll").exists()
    assert not publication.root.exists()


def test_cancel_or_failure_removes_only_temporary_attempt(tmp_path):
    publication = prepare(tmp_path)
    publication.cleanup()
    assert (publication.target / "App.exe").read_bytes() == b"old"
    assert not publication.root.exists()


def test_success_exit_without_expected_executable_preserves_previous(tmp_path):
    publication = prepare(tmp_path)
    (publication.staged / "App.exe").unlink()
    with pytest.raises(OSError, match="expected executable"):
        publication.publish()
    publication.cleanup()
    assert (publication.target / "App.exe").read_bytes() == b"old"


@pytest.mark.parametrize("failure_at", [1, 2])
def test_locked_output_or_failed_swap_restores_previous(tmp_path, monkeypatch, failure_at):
    from exe_builder.build import output_publication
    publication = prepare(tmp_path)
    replace = output_publication.os.replace
    calls = []

    def fail_once(source, target):
        calls.append((source, target))
        if len(calls) == failure_at:
            raise PermissionError("locked")
        replace(source, target)

    monkeypatch.setattr(output_publication.os, "replace", fail_once)
    with pytest.raises(OSError, match="Previous output is preserved"):
        publication.publish()
    publication.cleanup()
    assert (publication.target / "App.exe").read_bytes() == b"old"


def test_failed_rollback_keeps_backup_and_reports_recovery_path(tmp_path, monkeypatch):
    from exe_builder.build import output_publication
    publication = prepare(tmp_path)
    replace = output_publication.os.replace

    def fail_after_backup(source, target):
        if Path(target) == publication.target:
            raise PermissionError("locked")
        replace(source, target)

    monkeypatch.setattr(output_publication.os, "replace", fail_after_backup)
    with pytest.raises(OSError, match="preserved at") as error:
        publication.publish()
    publication.cleanup()
    assert str(publication.backup) in str(error.value)
    assert (publication.backup / "App.exe").read_bytes() == b"old"


def test_cleanup_rejects_directory_outside_its_output_parent(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    sentinel = other / "keep.txt"
    sentinel.touch()
    publication = OutputPublication(tmp_path / "output" / "App", other)
    with pytest.raises(OSError, match="Unsafe"):
        publication.cleanup()
    assert sentinel.exists()


def test_project_snapshot_excludes_nested_staging_and_old_output(tmp_path):
    (tmp_path / "main.py").write_text("print('hello')")
    publication = prepare(tmp_path)
    snapshot = Path(project_data_snapshot(tmp_path, publication, tmp_path))
    assert (snapshot / "main.py").is_file()
    assert not (snapshot / "App").exists()
    assert not any(path.name.startswith(".exe-builder-") for path in snapshot.rglob("*"))


@pytest.mark.parametrize("name", ["previous", "work", "spec", "assets", "dist"])
def test_application_name_cannot_collide_with_temporary_directories(tmp_path, name):
    target = tmp_path / name
    target.mkdir()
    (target / (name + ".exe")).write_bytes(b"old")
    publication = OutputPublication.create(target)
    publication.staged.mkdir()
    (publication.staged / (name + ".exe")).write_bytes(b"new")
    (publication.root / "work").mkdir()
    publication.publish()
    assert (target / (name + ".exe")).read_bytes() == b"new"


def test_publication_cannot_replace_its_source_directory(tmp_path):
    source = tmp_path / "Project" / "main.py"
    source.parent.mkdir()
    source.write_text("print('keep my source')")
    with pytest.raises(OSError, match="contains the source project"):
        OutputPublication.create(source.parent, source=source)
    assert source.read_text() == "print('keep my source')"
    assert not list(tmp_path.glob(".exe-builder-*"))
