"""Publish a completed build without deleting the last working application."""
from dataclasses import dataclass
from pathlib import Path
import os
import shutil
import tempfile


def protect_source(target, source):
    """A successful publish must never replace the project's source directory."""
    target = Path(target).resolve()
    source = Path(source).resolve()
    if source == target or target in source.parents:
        raise OSError("The output application folder contains the source project. Choose another output folder or executable name.")


@dataclass
class OutputPublication:
    target: Path
    root: Path
    committed: bool = False

    @classmethod
    def create(cls, target, *, source=None):
        target = Path(target).absolute()
        if source is not None:
            protect_source(target, source)
        if target.is_symlink() or (target.exists() and not target.is_dir()):
            raise OSError("The output destination must be an application folder without links.")
        if target.exists() and getattr(target.stat(), "st_file_attributes", 0) & 0x400:
            raise OSError("The output destination cannot be a junction.")
        root = Path(tempfile.mkdtemp(prefix=".exe-builder-", dir=target.parent)).resolve()
        (root / "dist").mkdir()
        return cls(target, root)

    @property
    def dist(self):
        return self.root / "dist"

    @property
    def staged(self):
        return self.dist / self.target.name

    @property
    def backup(self):
        return self.root / "previous"

    def _validate(self):
        if (self.root.parent != self.target.parent.resolve()
                or not self.root.name.startswith(".exe-builder-")
                or self.root.is_symlink()
                or self.root.resolve() != self.root):
            raise OSError("Unsafe temporary build directory; refusing to change output.")

    def _validate_destination(self):
        if (self.target.is_symlink() or (self.target.exists()
                and getattr(self.target.stat(), "st_file_attributes", 0) & 0x400)):
            raise OSError("The output destination cannot be a link or junction.")
        if self.target.exists() and not self.target.is_dir():
            raise OSError("The output destination is no longer an application folder.")

    def publish(self, on_replaced=None):
        self._validate()
        self._validate_destination()
        executable = self.staged / (self.target.name + ".exe")
        if not executable.is_file():
            raise OSError(f"The build did not produce the expected executable: {executable.name}")
        moved_previous = False
        try:
            if self.target.exists():
                os.replace(self.target, self.backup)
                moved_previous = True
            os.replace(self.staged, self.target)
        except OSError as error:
            if moved_previous:
                try:
                    os.replace(self.backup, self.target)
                except OSError as restore_error:
                    raise OSError(
                        f"Could not restore the previous build. It is preserved at {self.backup}. "
                        f"Close applications using these files before recovering it: {restore_error}"
                    ) from error
            raise OSError(
                "Could not replace the application folder. Close the running application "
                f"or other programs using its files, then retry. Previous output is preserved. {error}"
            ) from error
        self.committed = True
        if moved_previous and on_replaced is not None:
            try:
                on_replaced(self.backup)
            except OSError:
                pass
        self.cleanup()
        return str(self.target)

    def cleanup(self):
        self._validate()
        # An un-restored backup is the only remaining working copy. Never erase it.
        if not self.backup.exists():
            shutil.rmtree(self.root, ignore_errors=True)
        elif self.committed:
            # Publication succeeded; a locked backup can safely remain for recovery.
            try:
                shutil.rmtree(self.backup)
            except OSError:
                return
            shutil.rmtree(self.root, ignore_errors=True)


def project_data_snapshot(project_root, publication, output_folder):
    """Keep generated output out of automatic project-data collection."""
    source = Path(project_root).resolve()
    output = Path(output_folder).resolve()
    destination = publication.root / "assets"

    def ignore(directory, names):
        here = Path(directory).resolve()
        return [name for name in names if name.startswith(".exe-builder-")
                or (here == output and name in ("build", "spec", publication.target.name))]

    shutil.copytree(source, destination, ignore=ignore)
    return str(destination)
