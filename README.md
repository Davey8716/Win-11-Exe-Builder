# Win 11 → EXE Builder

A Windows GUI for building Python and C# applications and packaging them in setup EXEs.

- **Python EXE Builder** packages a script or project with PyInstaller.
- **C# .NET Publish** publishes an SDK-style C# project with the .NET SDK.
- **Installer Builder** packages an existing EXE and its supporting files into a standalone Windows installer.
- **Build EXE + Installer** builds an application and its installer in one run.

The app provides guided configuration, saved setups, validation, live build logs, cancellation, output naming, and optional post-build actions. Environment Sync can also compare and align packages across local Python installations.

If this tool saves you time, consider starring the repository or sponsoring its development.

## Requirements

- Windows 11 and Python 3.11 or newer.
- `PySide6`, `psutil`, and `send2trash` to run the GUI.
- PyInstaller in each interpreter used to build Python apps.
- A .NET SDK on the system path for C# publishing.
- PySide6, PyInstaller, and cryptography in the interpreter selected for installer builds. Installer Builder can check these dependencies and copy an install command.

Generated installers are standalone and unsigned. Their recipients do not need Python, PyInstaller, or Inno Setup.

## Run from source

Clone the repository, open a terminal in its root, and run:

```powershell
python -m pip install PySide6 psutil send2trash pyinstaller
python -m exe_builder
```

For installer builds, install the additional dependencies into the interpreter selected in **Installer Builder → Compiler Settings**:

```powershell
& "C:\path\to\selected\python.exe" -m pip install -r requirements-installer.txt
```

## Build an application

Choose **Python EXE Builder** or **C# .NET Publish**, then follow the sidebar to select your inputs, output folder, and build options. The output folder name is used as the executable name by default; you can enter a custom name and add date/time suffixes. Saved configurations can be restored, imported, and exported.

Python builds use the selected interpreter and produce a folder containing the EXE and its supporting files. Keep the EXE and `_internal` folder together when moving the application. Choose **Console** as the application type for command-line tools.

C# builds require an SDK-style `.csproj` and support `win-x64` and `win-arm64`. They default to self-contained deployment; framework-dependent builds require the matching .NET runtime on the recipient's machine. Single-file and trimming options are also available. Trimming may require additional project configuration.

Builds are staged before replacing existing output, so a failed or cancelled build preserves the previous working version. Batch builds publish each variant separately. Windows may cache an old icon when rebuilding with the same filename; a unique name helps avoid this.

## Match project and output folders

In the options menu (☰), choose your projects and output master folders. Project and output pickers start in these folders, or on the Desktop until a master folder is chosen. Switch on **Match project output folders** to create empty folders on either side for immediate folder names missing from the other master folder. While switched on, the builder checks both folders every two seconds while it is running, including after a restart. It does not copy files or build EXEs.

## Build an installer

In **Installer Builder**, configure the application details, files, shortcuts, uninstaller, documentation, installation mode, and compiler settings. Select an existing EXE and its supporting files, or start from a saved Python build. The generated setup EXE is placed in a subfolder named after the setup filename within the selected installer output folder (or the Desktop by default).

Installers support current-user and all-users installation, optional password protection and payload encryption. All-users installation requests administrator permission. Passwords are never saved in presets and must be re-entered after restoring a protected configuration. A generated setup permits one instance per application at a time.

To build both together, configure the application and installer, then select **Build EXE + Installer**. **Build Both** uses the freshly built application and its supporting files. Each installer is placed in a labelled sibling folder beside its application output, with the setup EXE in its own named subfolder. Batch builds create an installer for each completed variant.

## Project-specific PyInstaller settings

When PyInstaller cannot discover a dependency, add `.python-exe-builder.json` at the project root:

```json
{
  "schema_version": 1,
  "pyinstaller": {
    "hidden_imports": ["package.dynamic_module"],
    "collect_all": ["package_with_data_or_binaries"],
    "exclude_modules": ["unused_optional_package"]
  }
}
```

The manifest also supports `search_paths` and `data_files` with `source` and `destination` fields. Sources are relative to the project root; destinations are relative to the bundled application. Invalid fields or values stop the build with an error.

## Configuration and logs

Local state is stored in `%LOCALAPPDATA%\EXEBuilder\`; installer presets are stored in `%LOCALAPPDATA%\EXE Setup Builder\Presets`. Configuration backups are saved in the master configuration folder chosen in the app. Imports must be inside that folder; missing source paths can be corrected after import. Passwords and machine-local installer interpreter paths are not included in installer presets.

Build logs are written to the selected output folder and update while a build runs. Environment Sync uses pip and may download packages; .NET publishing may restore packages over the network. The builder does not automatically fix incompatible or missing project dependencies.

## Tests

Close any running builder instance, then run:

```powershell
python -m pip install -r Tests/requirements-dev.txt
python -m pytest Tests
```

Use a compatible Python 3.11+ environment with the GUI runtime packages installed.
