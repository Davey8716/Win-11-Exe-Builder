# Executed only after installer_runtime verifies the script and job bytes.
$ErrorActionPreference = 'Stop'
$job = $global:InstallJob
$manifest = $job.manifest
$utf8 = New-Object Text.UTF8Encoding($false)
$backups = New-Object 'System.Collections.Generic.List[object]'
$createdDirs = New-Object 'System.Collections.Generic.List[string]'
$registryTouched = $false
$oldRegistry = $null
$registry = $null
$memory = $null
$zip = $null
$backupRoot = $null

function Check-Cancellation {
    if ($job.cancel_marker -and [IO.File]::Exists($job.cancel_marker)) {
        throw [OperationCanceledException]::new('Installation cancelled.')
    }
}

function Report-Progress([int]$percent) {
    if ($job.progress) {
        # Progress reporting must never interrupt installation or rollback.
        try { [IO.File]::WriteAllText($job.progress, [string]$percent, $utf8) } catch { }
    }
}

function Hash-Bytes([byte[]]$data) {
    return ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($data))).Replace('-', '').ToLower()
}

function Assert-NoLinks([string]$path) {
    $cursor = [IO.Path]::GetFullPath($path)
    while ($cursor) {
        if (Test-Path -LiteralPath $cursor) {
            if ((Get-Item -LiteralPath $cursor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Installation paths cannot contain links or junctions: $cursor"
            }
        }
        $parent = [IO.Path]::GetDirectoryName($cursor)
        if ($parent -eq $cursor) { break }
        $cursor = $parent
    }
}

function Ensure-Directory([string]$path) {
    Assert-NoLinks $path
    if (!(Test-Path -LiteralPath $path)) {
        $parent = [IO.Path]::GetDirectoryName($path)
        if ($parent) { Ensure-Directory $parent }
        [void][IO.Directory]::CreateDirectory($path)
        $createdDirs.Add($path)
    }
    if (!(Test-Path -LiteralPath $path -PathType Container)) { throw "A file blocks the directory: $path" }
}

function Save-Original([string]$path) {
    Assert-NoLinks $path
    Ensure-Directory ([IO.Path]::GetDirectoryName($path))
    $backup = $null
    if (Test-Path -LiteralPath $path) {
        if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "A directory blocks the file: $path" }
        $backup = Join-Path $backupRoot ([Guid]::NewGuid().ToString())
        [IO.File]::Copy($path, $backup)
    }
    $backups.Add([pscustomobject]@{path=$path; backup=$backup})
}

function Write-Managed([string]$path, [byte[]]$bytes) {
    Save-Original $path
    [IO.File]::WriteAllBytes($path, $bytes)
}

function Make-Shortcut([string]$path, [string]$target, [string]$arguments, [string]$working) {
    Save-Original $path
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($path)
    $shortcut.TargetPath = $target
    $shortcut.Arguments = $arguments
    $shortcut.WorkingDirectory = $working
    $shortcut.Save()
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell)
    $shortcutRecords[$path] = Hash-Bytes ([IO.File]::ReadAllBytes($path))
}

try {
    Check-Cancellation
    Add-Type -AssemblyName System.IO.Compression
    $destination = [IO.Path]::GetFullPath($job.destination).TrimEnd('\')
    if ($destination -eq [IO.Path]::GetPathRoot($destination).TrimEnd('\')) { throw 'Choose a dedicated application folder.' }
    $windows = [IO.Path]::GetFullPath($env:SystemRoot).TrimEnd('\')
    if ($destination.Equals($windows, [StringComparison]::OrdinalIgnoreCase) -or
        $destination.StartsWith($windows + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Cannot install inside Windows.' }
    Assert-NoLinks $destination
    $admin = $job.mode -eq 'admin'
    if ($admin -and !([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator permission is required.' }
    $id = [Guid]::Parse($manifest.app_id).ToString()
    if ($admin) {
        $metadataRoot = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'EXE Setup Builder\Installations'
        $registry = "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\EXESetup-$id"
    } else {
        $metadataRoot = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'EXE Setup Builder'
        $registry = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\EXESetup-$id"
    }
    Assert-NoLinks $metadataRoot
    Ensure-Directory $metadataRoot
    if ($admin) {
        # Persistent elevated code and uninstall records must not live in a user-writable target.
        $acl = New-Object Security.AccessControl.DirectorySecurity
        $acl.SetAccessRuleProtection($true, $false)
        foreach ($rule in @(@('S-1-5-18', 'FullControl'), @('S-1-5-32-544', 'FullControl'), @('S-1-5-32-545', 'ReadAndExecute'))) {
            $sid = New-Object Security.Principal.SecurityIdentifier($rule[0])
            $access = New-Object Security.AccessControl.FileSystemAccessRule($sid, $rule[1], 'ContainerInherit,ObjectInherit', 'None', 'Allow')
            $acl.AddAccessRule($access)
        }
        Set-Acl -LiteralPath $metadataRoot -AclObject $acl
    }
    $metadata = Join-Path $metadataRoot $id
    Ensure-Directory $metadata
    $backupRoot = Join-Path $metadata ([Guid]::NewGuid().ToString())
    Ensure-Directory $backupRoot
    $recordPath = Join-Path $metadata 'install.json'
    $helperPath = Join-Path $metadata 'Uninstall.exe'
    $uninstallName = [IO.Path]::GetFileNameWithoutExtension($manifest.executable) + ' Uninstall.exe'
    $uninstallPath = Join-Path $destination $uninstallName
    $old = $null
    $uninstaller = $manifest.uninstaller
    if (!$uninstaller) { throw 'Missing uninstaller settings.' }
    $recordedFiles = @{}
    $shortcutRecords = @{}
    $oldDirs = @()
    if (Test-Path -LiteralPath $recordPath) {
        if (!$uninstaller.enabled) { throw 'Uninstall the existing application before disabling its uninstaller.' }
        $old = [IO.File]::ReadAllText($recordPath) | ConvertFrom-Json
        if (![string]::Equals($old.destination, $destination, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'This application is already installed in another folder. Uninstall it before changing its location.'
        }
        foreach ($file in $old.files.PSObject.Properties) { $recordedFiles[$file.Name] = $file.Value }
        foreach ($file in $old.shortcuts.PSObject.Properties) { $shortcutRecords[$file.Name] = $file.Value }
        $oldDirs = @($old.directories)
    }
    if (Test-Path -LiteralPath $registry) {
        $oldRegistry = @{}
        $key = Get-Item -LiteralPath $registry
        foreach ($name in $key.GetValueNames()) {
            $oldRegistry[$name] = @{value=$key.GetValue($name); kind=$key.GetValueKind($name).ToString()}
        }
    }
    $bytes = [IO.File]::ReadAllBytes($job.archive)
    if ((Hash-Bytes $bytes) -ne $job.archive_hash) { throw 'Application package was changed or damaged.' }
    $memory = New-Object IO.MemoryStream(,$bytes)
    $zip = New-Object IO.Compression.ZipArchive($memory, [IO.Compression.ZipArchiveMode]::Read)
    $expected = @{}
    foreach ($property in $manifest.files.PSObject.Properties) { $expected[$property.Name] = $property.Value }
    $seen = @{}
    [long]$totalBytes = 0
    [long]$installedBytes = 0
    foreach ($entry in $zip.Entries) { $totalBytes += $entry.Length }
    Report-Progress 25
    $buffer = New-Object byte[] 1048576
    foreach ($entry in $zip.Entries) {
        Check-Cancellation
        $relative = $entry.FullName.Replace('/', '\')
        $target = [IO.Path]::GetFullPath((Join-Path $destination $relative))
        if (!$target.StartsWith($destination + '\', [StringComparison]::OrdinalIgnoreCase) -or
            $relative.Contains(':') -or $seen.ContainsKey($target) -or !$expected.ContainsKey($entry.FullName)) {
            throw 'Invalid application path in package.'
        }
        Assert-NoLinks $target
        $seen[$target] = $true
        $stream = $entry.Open()
        $contents = New-Object IO.MemoryStream
        try {
            while (($count = $stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                Check-Cancellation
                $contents.Write($buffer, 0, $count)
            }
            $fileBytes = $contents.ToArray()
        }
        finally { $stream.Dispose(); $contents.Dispose() }
        if ((Hash-Bytes $fileBytes) -ne $expected[$entry.FullName]) { throw 'Damaged application file.' }
        Write-Managed $target $fileBytes
        $recordedFiles[$entry.FullName] = $expected[$entry.FullName]
        $installedBytes += $entry.Length
        Report-Progress (25 + [int][Math]::Floor(55 * $installedBytes / [Math]::Max(1, $totalBytes)))
    }
    if ($seen.Count -ne $expected.Count) { throw 'Missing application files.' }
    Report-Progress 80
    Check-Cancellation
    if ($uninstaller.enabled) {
        $uninstallBytes = [IO.File]::ReadAllBytes($job.uninstaller_path)
        if ((Hash-Bytes $uninstallBytes) -ne $job.uninstaller_hash) { throw 'Uninstaller was changed or damaged.' }
        if ($old) {
            $oldName = if ($old.uninstaller_filename) { [string]$old.uninstaller_filename } else { 'Uninstall.exe' }
            if ([IO.Path]::GetFileName($oldName) -ne $oldName -or $oldName -notlike '*Uninstall.exe') {
                throw 'Invalid previous uninstaller filename.'
            }
            $oldPath = Join-Path $destination $oldName
            Assert-NoLinks $oldPath
            if ($oldName -ne $uninstallName -and [IO.File]::Exists($oldPath) -and
                [IO.File]::Exists($helperPath) -and !$expected.ContainsKey($oldName) -and
                (Hash-Bytes ([IO.File]::ReadAllBytes($oldPath))) -eq (Hash-Bytes ([IO.File]::ReadAllBytes($helperPath)))) {
                Save-Original $oldPath
                [IO.File]::Delete($oldPath)
            }
        }
        Write-Managed $helperPath $uninstallBytes
        Write-Managed $uninstallPath $uninstallBytes
    }
    $legacy = Join-Path $metadata 'uninstall.ps1'
    Report-Progress 85
    Check-Cancellation
    if (Test-Path -LiteralPath $legacy) { Save-Original $legacy; [IO.File]::Delete($legacy) }
    $exe = Join-Path $destination $manifest.executable
    $safeName = ($manifest.name -replace '[<>:"/\\|?*\x00-\x1f]', '_').TrimEnd('.', ' ')
    if (!$safeName) { $safeName = 'Application' }
    $shortcuts = $manifest.shortcuts
    $programs = if ($admin) { [Environment]::GetFolderPath('CommonPrograms') } else { $job.user_programs }
    # Replace legacy uninstall links even when the new shortcut option is off.
    foreach ($path in @($shortcutRecords.Keys)) {
        if ([IO.Path]::GetFileName($path) -eq ('Uninstall ' + $safeName + '.lnk') -and
            $path.StartsWith($programs.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
            Assert-NoLinks $path
            if ([IO.File]::Exists($path) -and (Hash-Bytes ([IO.File]::ReadAllBytes($path))) -eq $shortcutRecords[$path]) {
                Save-Original $path
                [IO.File]::Delete($path)
                $shortcutRecords.Remove($path)
            }
        }
    }
    if ($shortcuts.no_folder) {
        Make-Shortcut (Join-Path $programs ($safeName + '.lnk')) $exe '' $destination
    } elseif (!$job.skip_start) {
        $folderName = $job.shortcut_folder
        if (!$folderName -or $folderName -match '[<>:"/\\|?*\x00-\x1f]' -or $folderName -in @('.', '..')) {
            throw 'Invalid Start Menu folder name.'
        }
        $menu = Join-Path $programs $folderName
        Make-Shortcut (Join-Path $menu ($safeName + '.lnk')) $exe '' $destination
        if ($shortcuts.website) {
            $url = Join-Path $menu ($safeName + ' website.url')
            if ($manifest.website -notmatch '^https?://[^\r\n]+$') { throw 'Invalid application website.' }
            Write-Managed $url ($utf8.GetBytes("[InternetShortcut]`r`nURL=$($manifest.website)`r`n"))
            $shortcutRecords[$url] = Hash-Bytes ([IO.File]::ReadAllBytes($url))
        }
        if ($uninstaller.enabled -and $uninstaller.shortcut) {
            Make-Shortcut (Join-Path $menu ('Uninstall ' + $safeName + '.lnk')) $uninstallPath '' $destination
        }
    }
    if ($shortcuts.desktop -and $job.desktop) {
        $desktop = if ($admin) { [Environment]::GetFolderPath('CommonDesktopDirectory') } else { $job.user_desktop }
        Make-Shortcut (Join-Path $desktop ($safeName + '.lnk')) $exe '' $destination
    }
    Report-Progress 90
    Check-Cancellation
    $registryTouched = $true
    if ($uninstaller.enabled -and $uninstaller.register) {
    [void](New-Item -Path $registry -Force)
    $values = @{DisplayName=$manifest.name; DisplayVersion=$manifest.version; Publisher=$manifest.publisher;
        InstallLocation=$destination; DisplayIcon=$exe; URLInfoAbout=$manifest.website;
        UninstallString=('"' + $uninstallPath + '"')}
    foreach ($name in $values.Keys) {
        [void](New-ItemProperty -LiteralPath $registry -Name $name -Value ([string]$values[$name]) -PropertyType String -Force)
    }
    [void](New-ItemProperty -LiteralPath $registry -Name NoModify -Value 1 -PropertyType DWord -Force)
    [void](New-ItemProperty -LiteralPath $registry -Name NoRepair -Value 1 -PropertyType DWord -Force)
    } elseif (Test-Path -LiteralPath $registry) { Remove-Item -LiteralPath $registry -Recurse -Force }
    $dirs = @($oldDirs) + @($createdDirs | Where-Object { $_ -ne $backupRoot -and $_ -ne $metadataRoot -and $_ -ne $metadata })
    $record = @{schema_version=1; app_id=$id; name=$manifest.name; destination=$destination;
        files=$recordedFiles; shortcuts=$shortcutRecords; directories=$dirs; mode=$job.mode; registry=$registry;
        uninstaller_filename=$uninstallName}
    Write-Managed $recordPath ($utf8.GetBytes(($record | ConvertTo-Json -Depth 12)))
    Report-Progress 98
    Check-Cancellation
    # Mark success before deleting backups; if the result cannot be written we roll back.
    [IO.File]::WriteAllText($job.result, '{"success":true}', $utf8)
} catch {
    $message = $_.Exception.Message
    $cancelled = $_.Exception -is [OperationCanceledException]
    $rollbackErrors = New-Object 'System.Collections.Generic.List[string]'
    for ($i = $backups.Count - 1; $i -ge 0; $i--) {
        $item = $backups[$i]
        try {
            Assert-NoLinks $item.path
            if ($item.backup) { [IO.File]::Copy($item.backup, $item.path, $true) }
            elseif ([IO.File]::Exists($item.path)) { [IO.File]::Delete($item.path) }
        } catch { $rollbackErrors.Add($_.Exception.Message) }
    }
    if ($registryTouched) {
        try {
            if (Test-Path -LiteralPath $registry) { Remove-Item -LiteralPath $registry -Recurse -Force }
            if ($oldRegistry) {
                [void](New-Item -Path $registry -Force)
                foreach ($name in $oldRegistry.Keys) {
                    [void](New-ItemProperty -LiteralPath $registry -Name $name -Value $oldRegistry[$name].value -PropertyType $oldRegistry[$name].kind -Force)
                }
            }
        } catch { $rollbackErrors.Add($_.Exception.Message) }
    }
    if ($rollbackErrors.Count) { $message += " Rollback needs attention: " + ($rollbackErrors -join '; ') }
    [IO.File]::WriteAllText($job.result, (@{success=$false; error=$message; cancelled=($cancelled -and !$rollbackErrors.Count)} | ConvertTo-Json), $utf8)
} finally {
    if ($zip) { $zip.Dispose() }
    if ($memory) { $memory.Dispose() }
    if ($backupRoot -and !$rollbackErrors.Count) {
        # Only delete files from the unique backup folder we created ourselves.
        foreach ($file in [IO.Directory]::GetFiles($backupRoot)) { [IO.File]::Delete($file) }
        [IO.Directory]::Delete($backupRoot, $false)
    }
    for ($i = $createdDirs.Count - 1; $i -ge 0; $i--) {
        try {
            $dir = $createdDirs[$i]
            if ([IO.Directory]::Exists($dir) -and [IO.Directory]::GetFileSystemEntries($dir).Length -eq 0) {
                [IO.Directory]::Delete($dir, $false)
            }
        } catch { }
    }
}
