"""Asynchronous standalone installer packaging. No Inno Setup dependency."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile

from PySide6.QtCore import QThread, Signal

from .payload import encode_payload


ROOT = Path(__file__).resolve().parent


class BuildCancelled(Exception):
    pass


class BuildThread(QThread):
    stage = Signal(str)
    log = Signal(str)
    succeeded = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.stop_requested = threading.Event()

    def cancel(self):
        self.stop_requested.set()

    def check_cancelled(self):
        if self.stop_requested.is_set():
            raise BuildCancelled()

    def run(self):
        try:
            output = self.build()
            self.succeeded.emit(str(output))
        except BuildCancelled:
            self.cancelled.emit()
        except Exception as error:
            self.failed.emit(str(error))

    def build(self):
        c = self.config
        c.validate()
        for module in ("PyInstaller", "cryptography"):
            if importlib.util.find_spec(module) is None:
                raise ValueError(f"Missing {module}. Install requirements-installer.txt in the Python environment running EXE Builder.")
        with tempfile.TemporaryDirectory(prefix="exe-setup-build-") as temporary:
            work = Path(temporary)
            bundle = work / "bundle"
            bundle.mkdir()
            theme_assets = work / "theme_assets"
            theme_assets.mkdir()
            for name in ("check_black.svg", "check_disabled.svg", "scroll_up_white.svg", "scroll_down_white.svg"):
                shutil.copyfile(ROOT.parents[1] / "Icons" / name, theme_assets / name)
            theme_data = ["--add-data", f"{theme_assets}{os.pathsep}theme_assets"]
            manifest = c.manifest()
            self.stage.emit("Packaging application files...")
            hashes = {}
            with zipfile.ZipFile(work / "files.zip", "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
                for source, destination in c.collect_files():
                    self.check_cancelled()
                    self.log.emit(f"Packaging {destination}")
                    digest = hashlib.sha256()
                    with source.open("rb") as incoming, archive.open(destination, "w", force_zip64=True) as outgoing:
                        while chunk := incoming.read(1024 * 1024):
                            self.check_cancelled()
                            digest.update(chunk)
                            outgoing.write(chunk)
                    hashes[destination] = digest.hexdigest()
            self.check_cancelled()
            data, security = encode_payload((work / "files.zip").read_bytes(), c.password, c.encrypt)
            (bundle / "payload.bin").write_bytes(data)
            manifest["security"] = security
            manifest["files"] = hashes
            manifest["documents"] = {}
            for kind, source in c.documents.items():
                if source:
                    filename = kind + Path(source).suffix.lower()
                    shutil.copyfile(source, bundle / filename)
                    manifest["documents"][kind] = filename
            (bundle / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            shutil.copyfile(ROOT / "install_worker.ps1", bundle / "install_worker.ps1")
            if c.uninstaller["enabled"]:
                self.stage.emit("Building graphical uninstaller...")
                identity = work / "uninstall_identity.json"
                identity.write_text(json.dumps({"app_id": c.app_id}), encoding="utf-8")
                uninstall_command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                                     "--onefile", "--windowed", "--noupx", "--name", "Uninstall",
                                     "--distpath", str(bundle), "--workpath", str(work / "uninstall-build"),
                                     "--specpath", str(work), "--paths", str(ROOT),
                                     "--add-data", f"{identity}{os.pathsep}."]
                uninstall_command += theme_data
                if c.icon:
                    uninstall_command += ["--icon", c.icon]
                uninstall_command += [str(ROOT / "uninstaller_runtime.py")]
                self.run_compiler(uninstall_command, work, work / "uninstall-build.log")
                uninstaller = bundle / "Uninstall.exe"
                if not uninstaller.is_file() or uninstaller.read_bytes()[:2] != b"MZ":
                    raise RuntimeError("The uninstaller build did not produce a Windows EXE.")
            self.stage.emit("Building standalone setup EXE (this can take a few minutes)...")
            command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
                       "--windowed", "--noupx", "--name", "Setup", "--distpath", str(work / "dist"),
                       "--workpath", str(work / "build"), "--specpath", str(work),
                       "--paths", str(ROOT), "--add-data", f"{bundle}{os.pathsep}bundle"]
            command += theme_data
            if c.icon:
                command += ["--icon", c.icon]
            # Version resources contain only data, never interpolated Python code.
            version_file = work / "version.txt"
            version_file.write_text(
                "VSVersionInfo(ffi=FixedFileInfo(filevers=(1,0,0,0), prodvers=(1,0,0,0), "
                "mask=0x3f, flags=0, OS=0x40004, fileType=0x1, subtype=0, date=(0,0)), "
                "kids=[StringFileInfo([StringTable('040904B0', [" + ",".join(
                    f"StringStruct({key!r}, {value!r})" for key, value in {
                        "CompanyName": c.publisher, "FileDescription": c.name + " Setup",
                        "ProductName": c.name, "ProductVersion": c.version,
                        "FileVersion": c.version, "OriginalFilename": c.filename + ".exe",
                    }.items()) + "])]), VarFileInfo([VarStruct('Translation', [1033,1200])])])",
                encoding="utf-8")
            command += ["--version-file", str(version_file), str(ROOT / "installer_runtime.py")]
            log_file = work / "build.log"
            self.run_compiler(command, work, log_file)
            self.check_cancelled()
            generated = work / "dist" / "Setup.exe"
            if not generated.is_file() or generated.read_bytes()[:2] != b"MZ":
                raise RuntimeError("The build did not produce a valid Windows EXE.")
            self.stage.emit("Saving setup EXE...")
            c.output.parent.mkdir(parents=True, exist_ok=True)
            staging = None
            try:
                with tempfile.NamedTemporaryFile(dir=c.output.parent, prefix=".setup-", suffix=".tmp", delete=False) as target:
                    staging = Path(target.name)
                    with generated.open("rb") as source:
                        shutil.copyfileobj(source, target)
                self.check_cancelled()
                os.replace(staging, c.output)
            finally:
                if staging:
                    staging.unlink(missing_ok=True)
            return c.output

    def run_compiler(self, command, work, log_file):
        environment = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(work / "cache"))
        with log_file.open("w", encoding="utf-8") as log_output:
            process = subprocess.Popen(command, cwd=work, stdout=log_output, stderr=subprocess.STDOUT,
                                       env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
            position = 0
            while process.poll() is None:
                if self.stop_requested.wait(0.15):
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                    process.wait()
                    raise BuildCancelled()
                with log_file.open(encoding="utf-8", errors="replace") as reader:
                    reader.seek(position)
                    output = reader.read()
                    if output.strip():
                        self.log.emit(output.rstrip())
                    position = reader.tell()
        self.log.emit(log_file.read_text(encoding="utf-8", errors="replace")[-6000:])
        if process.returncode:
            raise RuntimeError("The EXE build failed. See Build Details for the compiler output.")
        self.check_cancelled()
