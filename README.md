**Updated as of 2026-11-19 for the PySide6 QtWidgets Python, C#/.NET, and installer build workflows**

# Win 11 → EXE Builder

If this tool saved you time or simplified your workflow, consider giving the repo a ⭐.

There is also a sponsor option available if you would like to support continued development.

---

## Overview

Win 11 → Python → EXE Builder is a Windows GUI tool with three independent build modes:

* **Python EXE Builder** converts Python scripts and projects into standalone executable folders with PyInstaller.
* **C# .NET Publish** publishes SDK-style C# projects with the installed .NET SDK.
* **Installer Builder** packages an existing application EXE and supporting files into a standalone Windows setup EXE.

The **Build EXE + Installer** page combines the configured application and installer
workflows into one run, producing a fresh application and its finished setup EXE.

The modes provide controlled PySide6 workflows for selection, validation, output naming, live build output, cancellation, and opening the published output. Python builds run PyInstaller through the interpreter you select, using `python -m PyInstaller`.

## Installer Builder

Select **Installer Builder** in the sidebar. On **Application Info**, use **Saved installer setups** to load an existing setup.
The Build Installer page also has a matching configuration
dropdown, **Save Configuration**, and **Delete** controls. Loading a saved configuration opens Build Installer
when its settings are ready, or the first section needing attention. Use **Continue** to progress through Application Info, Application
Folder, Application Files, Shortcuts, Uninstaller, Documentation, Installation Mode,
Compiler Settings, and Build Installer. Earlier unlocked tabs remain available for editing.
Valid sections show green frames and completion wording. Build Installer is enabled for
standalone builds when the complete configuration and required build tools are ready.

On **Application Info**, **Application source** starts with **New setup (manual)**.
The **Python builds** group lists saved Python configurations with a matching EXE in their output folder.
Selecting one copies it into the installer draft and fills the application
name, interpreter, icon, installer output folder, and setup filename. A single matching
existing build supplies its EXE and supporting files automatically; multiple matches
open a build chooser. If your configuration is missing, build it in the Python tab
and return to Installer Builder. If you cancel the chooser, you can select an EXE
on **Application Files**. Selection does not
start a build. Version, publisher, documentation, and other installer-only settings
remain as entered. Saved Python configuration changes do not update the draft automatically.

You can also select the application EXE manually and include its required supporting
files and folders, including PyInstaller's `_internal`.

To build the application and installer together, configure Python EXE Builder or
C# .NET Publish, then configure Installer Builder. Build Both automatically supplies
the freshly built EXE and its supporting files; no existing application EXE is required.
Choose **Build EXE + Installer** in the sidebar, select Python or C#, and review
the two readiness summaries. **Configure EXE** and **Configure Installer** return
to the corresponding settings; the sidebar returns to the combined page.

**Build Both** stays disabled until both configurations and their build tools are
ready. Enter required passwords in Installer Builder first. When ready, Build Both
confirms replacement of existing setup files upfront, builds the application,
and automatically compiles its installer from the exact completed EXE and all its
supporting files. No second build click or wizard confirmation is required.
Build All first completes the application batch, then produces one installer per
variant with distinct filenames. Completed outputs survive a later failure or cancellation.
Combined builds place each installer in a clearly labelled sibling folder: an EXE
at `Output\MyApp\MyApp.exe` gets its installer in
`Output\MyApp Installer\`. Each batch variant gets its own installer folder.
The standalone installer output setting is preserved and does not control combined builds.

The combined page displays progress and logs, with Cancel,
Open Output Folder and an explicit Run Installer action for the latest completed output.
It keeps the builder open and
suppresses global post-build launch, shortcut, pin, minimize and close actions for
that run. Saved installer presets are not overwritten automatically. Normal
application builds and standalone installer builds keep their separate actions.
When creating an installer for the currently running builder itself, select a
different build output folder so the running copy does not need to restart.

Select the installer build interpreter directly in **Compiler Settings**. Its
selection is independent of Python EXE Builder. On first installer use it starts
with the current Python-mode interpreter, then remembers its own selection.
Use **Check Dependencies** to check it and **Copy Install Command** for a
PowerShell command targeting that exact interpreter. Install dependencies using it:

```powershell
& "C:\path\to\selected\python.exe" -m pip install -r requirements-installer.txt
```

Replace the example path with the selected interpreter's full path.

Installer builds use their selected interpreter (Python 3.11 or newer), including
when running the packaged builder EXE. Compiler Settings shows its path and version.
The builder checks PySide6, PyInstaller, and cryptography in that interpreter;
the terminal's default Python is not used as a fallback. Rebuild older builder EXEs
to include this support and the required installer runtime resources.
Generated setup EXEs are standalone; recipients do not need Python,
PyInstaller, or Inno Setup. Builds are unsigned.

The installer supports documents, shortcuts, current-user and all-users installation,
password protection, optional payload encryption, and a graphical uninstaller.
Cancelled or failed installations offer **Retry** on the installation page once
the previous attempt has stopped. Successful uninstallation shows 100% for three
seconds, then closes automatically without a Close button. Failed or cancelled
uninstalls stay open for retry.
All-users installation requests administrator permission. Run Installer is an explicit
action after building; cancellation preserves settings and existing setup output.

Existing installer presets remain in `%LOCALAPPDATA%\EXE Setup Builder\Presets`.
Passwords are never saved. A restored password-protected configuration requires password
re-entry or explicit removal of its password requirement before building.

---

## Core Features

* Switch between independent Python and C#/.NET build modes; each retains its own recent selections and build inputs
* Select and validate Python interpreters, scripts or project entry scripts, `.ico` files, output folders, and automatically derived executable names
* Select SDK-style C# `.csproj` files, optional `.ico` files, output folders, automatically derived executable names, target runtimes, and publish options
* Validate readiness before enabling a build or publish action
* Run PyInstaller through the selected Python interpreter or publish C# projects in Release configuration through `dotnet`
* Stream build output to debug logs while a build is running
* Cancel an active build or publish
* Offer a built-in `No Icon` choice, recent file lists, reset helpers, and an explicit output-folder action
* Provide global build options for opening the output directory, minimizing or closing after a build, exit confirmation, and tooltips
* Environment Sync for scanning and matching package sets across local Python installs
* Save and restore named build setups for either mode, with import and export options
* Optionally run the built app or attempt to pin a Python or C# .NET build to the Windows taskbar

## Side tab workflow

The Python builder uses side tabs in this order: **Environment Sync → Interpreter → Icons → File → Output → Build**. Each completed selection opens the next tab. The Interpreter and File tabs include continue buttons, while Environment Sync and the icon are optional and can be skipped. Output advances when a valid output folder is selected; its folder name becomes the executable base name. Earlier tabs remain available so you can revise a selection. C# publishing uses side tabs for Icons, File, Output, and Build.

Selection summaries on later tabs show the earlier choices: Python Icons shows the interpreter, File adds the icon, and Output adds the Python file. In C# mode, File shows the icon and Output shows the icon and project file. The Python Build Summary remains the final review of all build inputs.

---

## C#/.NET Publish Mode

Choose **C# .NET Publish** from the build-mode toggle to publish an SDK-style
`.csproj` using the installed .NET SDK. The builder publishes `Release` output
to `<output folder>\<executable name>`. It supports `win-x64` and `win-arm64`
targets. **Self-contained** includes the .NET runtime and is the default. With it
off, the recipient needs the matching .NET runtime. **Single file** is independent
and can be combined with either deployment type. **Trim** enables Self-contained;
turning Self-contained off clears Trim. With all three off, the app publishes as
a framework-dependent folder.

The executable name and optional `.ico` are passed as publish-time MSBuild
properties; the selected project file is never changed. With **No Icon**, the
builder clears `ApplicationIcon` for this publish, including a value set in the
project. A project that supplies a separate `Win32Resource` must remove that
resource itself before **No Icon** can be guaranteed. Trim can reduce output
size, but applications that rely on reflection or dynamic loading may require
additional project configuration. C# publishing runs `dotnet clean` first so
an icon embedded by an earlier build is not reused from .NET build outputs.
The output folder has an explicit **Open
Output Folder** action as well as the existing post-build option. Build options
also include **Run Built App**, which starts the exact executable that was just
created after a successful Python or C# build.

When an icon is selected, the builder also copies it beside the published EXE
as `_exe_builder_tray_icon.ico`, including for single-file output. A C# app can
opt in by using this file when it has no explicit tray icon:

```csharp
var path = Path.Combine(AppContext.BaseDirectory, "_exe_builder_tray_icon.ico");
if (notifyIcon.Icon is null && File.Exists(path))
    notifyIcon.Icon = new System.Drawing.Icon(path);
```

Add this where a WinForms app configures its `NotifyIcon`, before making the
icon visible. Other tray frameworks can use the same file path. When **No Icon**
is selected, the builder removes its previously generated tray file; an app's
explicit tray icon remains under the app's control. The builder also leaves any
file with that name that it did not generate untouched.

---

## Environment Sync

Environment Sync scans Python installs under:

```text
AppData\Local\Programs\Python
```

It compares installed package sets across discovered Python profiles, identifies missing or mismatched packages, and can install matching package versions where needed.

This feature does not decide whether a package is compatible with a Python version. It only attempts to align installed package names and versions across the local Python environments it can scan.

---

## Protected Folders

Avoid building in protected or restricted folders, such as Pictures or Music.

These locations may block file writes and cause build failures or stalled output. The app checks whether the selected output folder is writable before starting a build.

---

## Icon Behavior

Windows aggressively caches application icons.

If you rebuild an EXE with the same filename:

* The EXE updates correctly
* The embedded icon updates correctly
* Windows may still display the old icon

This is Windows Explorer caching behavior, not a bug in the builder or PyInstaller.

Recommended solution:

Use a unique filename for each build.

Built-in naming options:

* No date/time appended
* ISO date/time formats
* UK date/time formats
* USA date/time formats
* Build all date/time output variants
* Append Python version

Practical rule:

* Same filename: possible stale icon
* Unique filename: correct icon display is much more reliable

---

## Output Naming and Multiple Builds

The executable base name defaults to the selected output folder name. Turn off
**Use output folder name** to enter a custom name without a path or `.exe`
extension. Changing output folders then preserves that name. Both modes remember
this choice in local state and saved setups. The generated app folder and executable names include optional additions:

* The selected date/time format
* The selected Python-version suffix

If two builds produce the same final name in the same output folder, a successful
later build replaces the earlier generated folder. Python and C# compile in a
temporary folder and replace the application only after the expected EXE exists.
Failure or cancellation preserves the last working output. If replacement fails
because files are in use, close the running application and retry. If restoring
a previous folder is blocked, the error reports its preserved backup location.
Builds also reject destinations that would replace their source project folder.
Date/time batch outputs are committed individually; completed variants survive
failure or cancellation of a later variant.

Choose a date/time format with enough precision, enable the Python-version suffix
when useful, or select a different output folder when you need separate outputs.

Python's **Application type** selector offers **Windowed** (the default) and
**Console**. Choose Console for command-line tools or terminal diagnostics. This
choice is remembered in saved setups; Python packaging remains a folder build.

---

## Requirements

* Windows 11
* Python 3.11+ recommended for running the PySide6 GUI
* Runtime packages for the GUI, including:
  * `PySide6`
  * `psutil`
  * `send2trash`
* PyInstaller installed in each Python interpreter used for Python builds
* An installed .NET SDK for C#/.NET Publish mode

The selected Python build interpreter is the interpreter used for `python -m PyInstaller`. If PyInstaller is missing from that interpreter, the build will not start and the app will show an install prompt. C#/.NET Publish requires an SDK-style `.csproj` and a `dotnet` SDK available on the system path.

Test coverage is intended to be run from a compatible Python 3.11+ environment with PySide6 installed.

### Project-specific PyInstaller dependencies

A project can add `.python-exe-builder.json` at its project root when
PyInstaller cannot discover a dynamically imported dependency. Version 1
supports only validated Python module names:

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

The manifest also accepts `search_paths` (source directories relative to the
project root) and `data_files` (objects with `source` and `destination` fields).
For example, `"search_paths": ["../companion"]` makes a sibling package
available to PyInstaller, while `"data_files": [{"source": "../companion/assets",
"destination": "assets"}]` bundles its assets. Sources are resolved relative
to the project root; destinations are relative to the bundled application.

`hidden_imports` maps to PyInstaller's `--hidden-import` option. `collect_all`
maps to `--collect-all`, which includes the package's submodules, data files,
and binaries. `exclude_modules` maps to `--exclude-module`; exclusions override
matching `collect_all` entries, including any builder default collection.
Tkinter is not forced into every application; PyInstaller discovers it when
the project actually imports it.
All arrays are optional. Unknown fields, duplicate or invalid module names,
malformed JSON, and unsupported schema versions stop the build with an error.
Raw PyInstaller arguments and filesystem paths are not accepted.

---

## Limitations

This tool does not:

* Determine compatibility of libraries with specific Python versions
* Fix broken or unsupported dependencies
* Modify, downgrade, or patch packages except when Environment Sync is explicitly used to install matching versions
* Automatically resolve PyInstaller-specific issues that are not declared in a project manifest

It assumes a working Python environment and focuses on providing a safer, more predictable build process.

---

## Distribution

* This repository contains source code only
* Users must run locally or build their own executable from the source code.

---

## Local State and Portability

Settings and recent selections are stored locally on the user's machine in:

```text
%LOCALAPPDATA%\EXEBuilder\
```

The app stores the two workflows and global preferences separately:

```text
python_exe_builder_state.json
csharp_exe_builder_state.json
installer_exe_builder_state.json
exe_builder_preferences.json
```

On first run after upgrading, a legacy `exe_builder_state.json` file is split
into these files when no newer state files already exist.

No builder state is embedded inside generated executables. Environment Sync can
use pip to download packages, and .NET publishing may restore packages over the
network. Links in the app can also open external websites.

For PyInstaller onedir output, the generated EXE and its `_internal` folder must remain together. The generated application can be moved as long as that output structure is preserved.

Saved Python/C# setup backups now export version 2, including naming mode and the
Python application type. Version 1 backups remain importable with automatic folder
naming and Windowed defaults. Legacy Trim-only C# setups enable Self-contained.
On startup, a small themed wizard asks you to choose a master configuration folder
if one is not configured. All configuration exports save dated JSON backups there;
imports and configuration drag-and-drop accept backups directly inside that folder.
Copy older backups into the folder before importing them. Use **Configurations →
Open configuration folder** or **Change configuration folder** to manage the location.
Changing the folder leaves existing backups in place. The folder preference survives
restarts; internal application state and installer presets keep their usual locations.
Installer interpreter paths stay in machine-local state, outside installer presets.
Installer Builder also remembers the open saved setup in machine-local state and
reloads its saved settings after restart. Unsaved edits and passwords are not restored.

---

## Building and Running from Source

1. Install Python 3.11 or newer.
2. Install the GUI runtime packages:

   ```text
   python -m pip install PySide6 psutil send2trash
   ```

3. Install PyInstaller into every Python interpreter you want to use for Python builds:

   ```text
   python -m pip install pyinstaller
   ```

4. Clone the repository and change into its root directory.
5. Run the app from source:

   ```text
   python -m exe_builder
   ```

6. In the app, select the Python interpreter that has PyInstaller installed.
7. Select the entry script, optional icon, and output folder. The folder name becomes the EXE base name.
8. Start the build.

For C#/.NET publishing, install a .NET SDK, start the app, choose **C# .NET
Publish**, then select an SDK-style `.csproj`, output folder,
target runtime, and publish options before selecting **Publish**.

### Running the tests

Close any running instance of the builder first, then from the repository root
install the test dependencies and run the suite:

```text
python -m pip install -r Tests/requirements-dev.txt
python -m pytest Tests
```

Use a compatible Python environment with the GUI runtime packages installed.

---

## Build Output

For Python mode, the selected output folder contains the completed onedir app
folder and debug logs. Compiler work, spec files, and project-data snapshots are
temporary and are removed after publication or cancellation. Existing legacy
`build` and `spec` folders are left intact.

The final onedir app folder contains the generated executable and its supporting files.
Use Python mode's **Open Output Folder** button to open the latest complete app
folder that matches the current EXE and script naming base.

For C#/.NET Publish mode, the builder writes Release publish output to:

```text
<output folder>\<executable name>
```

The C# Output Select menu also offers the same ISO, UK, and USA date-only and
date-plus-time naming choices as Python mode. A selected format appends the
region and date/time to both the folder and executable name. Build All publishes
the no-date output plus all six dated outputs, or the two formats for one region.
Each output has its own publish log in the selected output folder. Each
published folder contains its executable and any files required by the selected
publish options. **Open Output Folder** opens the latest completed output for
the current selection.

---

## Debug Log Path

The application writes debug logs directly into the selected output folder during builds.

PyInstaller and `dotnet` output are written live, so the log can be opened
while a build is running to see its latest stage. Startup failures are also
recorded. The compiled builder clears its bundled DLL search paths when
launching the selected Python interpreter, then restores them for its own use.

For builds with a selected icon, the builder writes its embedded tray-icon runtime
hook to a temporary Python file. This also works from the packaged builder without
requiring loose Python source files in its `_internal` folder.

Python debug logs use timestamped names similar to:

```text
EXE_BUILDER_DEBUG_<name>_<date_time>.log
```

C#/.NET publish logs use the selected output folder and a name similar to:

```text
DOTNET_PUBLISH_DEBUG_<generated name>_<attempt timestamp>.log
```

The log is created alongside the final bundled app folder and retained when a
build fails or is cancelled.

Debug logs are used for diagnostics and troubleshooting. Changing this behavior incorrectly may interfere with diagnostics or cause unexpected behavior.

### Installer tab freeze diagnostics

Installer readiness checks run in the background. You can switch builder modes
and revisit unlocked installer sections while checks run. Continue and Build
remain disabled until current settings have been checked; Build performs a fresh
check before compilation starts. Editing settings discards outdated results.

In VS Code, select **Diagnose Installer Tab Switching** and launch with F5.
Reproduce the slow sidebar switches, then close the app. Repeat with Ctrl+F5
to compare the same configuration without debugging. Close the previous app
before each launch.

Each diagnostic session writes a separate JSONL file under
`.cache/ui-diagnostics/`; the terminal prints its full path. Reports include
the Python executable/version, debugger presence, section indexes, mode-switch
and sidebar-handler timings, validation durations, event-loop timings, and thread
stack locations for UI stalls over 500 ms.
They omit form values, passwords, source text, and local variables. Paths in
stack locations can include your Windows username.

Diagnostics are disabled by default. Outside VS Code, enable them by setting
`EXE_BUILDER_UI_DIAGNOSTICS=1` before starting the app. Use the normal launch
configuration, or unset that variable, to return to normal operation. A debugger
that suspends all threads can also pause the watchdog; compare both sessions
before attributing a stall to the application.
