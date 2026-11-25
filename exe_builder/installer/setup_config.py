"""The builder's validated input and portable installer manifest."""
from dataclasses import dataclass, field, replace
from pathlib import Path, PureWindowsPath
import uuid
import sys
from urllib.parse import urlsplit
from PySide6.QtCore import QStandardPaths


def normalize_website_address(value):
    value = value.strip()
    if ":" not in value.split("/")[0] and not any(c.isspace() for c in value):
        try:
            host = urlsplit("https://" + value).hostname or ""
            if "." in host and all(host.split(".")):
                return "https://" + value
        except ValueError:
            pass
    return value


def windows_name(value):
    reserved = {"CON", "PRN", "AUX", "NUL"} | {
        f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10)
    }
    return bool(value and value not in (".", "..")
                and not any(c in '<>:"/\\|?*' or ord(c) < 32 for c in value)
                and not value.endswith((".", " "))
                and value.split(".")[0].upper() not in reserved)


def safe_relative(value):
    path = PureWindowsPath(value)
    if path.is_absolute() or path.drive or not path.parts or not all(windows_name(p) for p in path.parts):
        raise ValueError(f"Unsafe installation path: {value}")
    return path.as_posix()


@dataclass
class SetupConfig:
    name: str
    version: str
    executable: str
    publisher: str = ""
    website: str = ""
    files: list = field(default_factory=list)
    location: int = 0
    custom_location: str = ""
    folder: str = "My App"
    allow_folder_change: bool = True
    shortcuts: dict = field(default_factory=dict)
    uninstaller: dict = field(default_factory=lambda: dict(enabled=True, register=True, shortcut=False))
    documents: dict = field(default_factory=dict)
    mode: str = "admin"
    ask_mode: bool = False
    override_mode: bool = False
    launch: bool = True
    output_folder: str = ""
    filename: str = "mysetup"
    icon: str = ""
    password: str = field(default="", repr=False)
    encrypt: bool = False
    application_from_combined: bool = False
    name_from_executable: bool = False
    folder_from_name: bool = False
    shortcuts_from_name: bool = False
    build_python: str = field(default_factory=lambda: "" if getattr(sys, "frozen", False) else sys.executable)

    @property
    def output(self):
        folder = Path(self.output_folder) if self.output_folder else Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
        )
        return folder.resolve() / self.filename / (self.filename + ".exe")

    @property
    def uninstaller_filename(self):
        return Path(self.executable).stem + " Uninstall.exe"

    @property
    def app_id(self):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, self.publisher.strip().casefold() + "/" + self.name.strip().casefold()))

    def with_executable_name(self, name):
        """Resolve automatic display and folder names for a combined build output."""
        if not self.name_from_executable:
            return self
        return replace(self, name=name,
                       folder=name if self.folder_from_name else self.folder,
                       shortcuts={**self.shortcuts, "folder": name if self.shortcuts_from_name
                                  else self.shortcuts.get("folder", "")})

    def validate(self, *, collect=True, check_cancelled=None):
        if not self.name.strip() or not self.version.strip():
            raise ValueError("Application name and version are required.")
        if not windows_name(self.folder):
            raise ValueError("Enter a valid application folder name on Application Folder.")
        if not windows_name(self.filename) or self.filename.lower().endswith(".exe"):
            raise ValueError("Enter a valid installer filename without .exe.")
        if not self.application_from_combined and (not Path(self.executable).is_file() or Path(self.executable).suffix.lower() != ".exe"):
            raise ValueError("Select an existing application EXE.")
        if self.location not in (0, 1, 2) or self.mode not in ("admin", "lowest"):
            raise ValueError("Invalid install location or mode.")
        if self.location == 2 and not PureWindowsPath(self.custom_location).is_absolute():
            raise ValueError("Enter an absolute custom installation location.")
        if self.icon and (not Path(self.icon).is_file() or Path(self.icon).suffix.lower() != ".ico"):
            raise ValueError("Select an existing .ico file.")
        if self.output_folder and not Path(self.output_folder).is_dir():
            raise ValueError("Select an existing output folder.")
        if self.output.parent.exists() and not self.output.parent.is_dir():
            raise ValueError("The installer output folder path is occupied by a file.")
        for path in self.documents.values():
            if path and (not Path(path).is_file() or Path(path).suffix.lower() not in (".txt", ".rtf")):
                raise ValueError("Documentation must be an existing .txt or .rtf file.")
        if not self.shortcuts.get("no_folder", True) and not windows_name(self.shortcuts.get("folder", "")):
            raise ValueError("Enter a valid Start Menu folder name.")
        if self.shortcuts.get("website") and not self.shortcuts.get("no_folder", True):
            if not self.website.lower().startswith(("https://", "http://")):
                raise ValueError("The website shortcut needs an http:// or https:// application website.")
        if not isinstance(self.uninstaller, dict) or any(
            type(self.uninstaller.get(key)) is not bool for key in ("enabled", "register", "shortcut")
        ):
            raise ValueError("Invalid Application Uninstaller settings.")
        if collect and not self.application_from_combined:
            self.collect_files(check_cancelled=check_cancelled)

    def collect_files(self, *, check_cancelled=None):
        check_cancelled = check_cancelled or (lambda: None)
        result = {}

        def add(source, destination):
            check_cancelled()
            source = Path(source).absolute()
            if source.is_symlink() or getattr(source.stat(), "st_file_attributes", 0) & 0x400:
                raise ValueError(f"Links and junctions cannot be packaged: {source}")
            if not source.is_file():
                raise ValueError(f"Application file no longer exists: {source}")
            destination = safe_relative(destination)
            if destination.split('/')[0].casefold() == ".exe-setup":
                raise ValueError("The .exe-setup folder is reserved for uninstall information.")
            if self.uninstaller.get("enabled", True) and destination.casefold() == self.uninstaller_filename.casefold():
                raise ValueError(f"{self.uninstaller_filename} is reserved for the generated uninstaller. Rename the application file or disable uninstaller creation.")
            key = destination.casefold()
            if key in result and result[key][0] != source:
                raise ValueError(f"Two files would install to {destination}. Remove one or select their parent folders.")
            result[key] = (source, destination)

        add(self.executable, Path(self.executable).name)
        for kind, source in self.files:
            check_cancelled()
            source = Path(source)
            if kind == "folder":
                if not source.is_dir() or source.is_symlink() or getattr(source.stat(), "st_file_attributes", 0) & 0x400:
                    raise ValueError(f"Choose an existing folder without links: {source}")
                def children():
                    for child in source.rglob("*"):
                        check_cancelled()
                        yield child

                for child in sorted(children()):
                    check_cancelled()
                    if child.is_symlink() or getattr(child.stat(), "st_file_attributes", 0) & 0x400:
                        raise ValueError(f"Links and junctions cannot be packaged: {child}")
                    if child.is_file():
                        add(child, str(Path(source.name) / child.relative_to(source)))
            elif kind == "file":
                add(source, source.name)
            else:
                raise ValueError("Unknown application file type.")
        keys = set(result)
        for _, destination in result.values():
            for parent in PureWindowsPath(destination).parents:
                if parent.as_posix().casefold() in keys:
                    raise ValueError(f"A file and folder have the same installation path: {destination}")
        output = self.output
        for source, _ in result.values():
            check_cancelled()
            if source.resolve() == output:
                raise ValueError("The installer output would replace a packaged application file.")
        return list(result.values())

    def manifest(self):
        return dict(schema_version=1, app_id=self.app_id, name=self.name, version=self.version,
                    publisher=self.publisher, website=self.website, executable=Path(self.executable).name,
                    location=self.location, custom_location=self.custom_location, folder=self.folder,
                    allow_folder_change=self.allow_folder_change, shortcuts=self.shortcuts, uninstaller=self.uninstaller,
                    mode=self.mode, ask_mode=self.ask_mode, override_mode=self.override_mode,
                    launch=self.launch)

    @classmethod
    def from_window(cls, w):
        i, f, s, d, m, c = (w.info_page, w.folder_page, w.shortcuts_page,
                            w.documentation_page, w.install_mode_page, w.compiler_page)
        selected_python = c.python_input.text()
        return cls(name=i.name_input.text().strip(), version=i.version_input.text().strip(),
                   build_python=selected_python.strip() if isinstance(selected_python, str) else "",
                   publisher=i.publisher_input.text().strip(), website=normalize_website_address(i.website_input.text()),
                   executable=w.files_page.executable_input.text().strip(), files=w.files_page.selected_entries(),
                   name_from_executable=i.sync_exe_name.isChecked(),
                   folder_from_name=not f.folder_edited,
                   shortcuts_from_name=not s.folder_edited,
                   location=f.location_input.currentIndex(), custom_location=f.custom_input.text().strip(),
                   folder=f.folder_input.text().strip(), allow_folder_change=f.allow_change.isChecked(),
                   shortcuts=dict(no_folder=s.no_start_menu_folder.isChecked(), folder=s.folder_input.text().strip(),
                                  change=s.allow_folder_change.isChecked(), skip=s.allow_no_folder.isChecked(),
                                  website=s.website_shortcut.isChecked(),
                                  desktop=s.desktop_shortcut.isChecked()),
                   uninstaller=dict(enabled=w.uninstaller_page.create_uninstaller.isChecked(),
                                    register=w.uninstaller_page.register_app.isChecked(),
                                    shortcut=False),
                   documents=dict(license=d.license_input.text().strip(), before=d.before_input.text().strip(),
                                  after=d.after_input.text().strip()),
                   mode=m.selected_mode(), ask_mode=m.ask_at_startup.isChecked(),
                   override_mode=m.allow_command_line_override.isChecked(),
                   launch=w.files_page.launch_after_install.isChecked(),
                   output_folder=c.output_folder_input.text().strip(), filename=c.effective_filename(),
                   icon=c.icon_input.text().strip(), password=c.password_input.text(),
                   encrypt=bool(c.password_input.text()) and c.encrypt_files.isChecked())
