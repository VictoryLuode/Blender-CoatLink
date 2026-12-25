<#
  CoatLink installer for Windows - PowerShell only, no bash, no git.

      .\install.ps1                      detect both halves and install
      .\install.ps1 -BlenderOnly         just the Blender add-on
      .\install.ps1 -CoatOnly            just the 3D-Coat half

      .\install.ps1 -BlenderAddons "C:\Users\you\AppData\Roaming\Blender Foundation\Blender\5.2\scripts\addons" `
                    -CoatScripts  "C:\Users\you\Documents\3DCoat\UserPrefs\Scripts" `
                    -CoatDir      "D:\Program Files\3DCoat-2026"

  If Windows refuses to run the script, start it like this instead:

      powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1

  Use -Uninstall with the same target arguments to remove installed files.
#>
[CmdletBinding()]
param(
    [string] $BlenderAddons,
    [string] $CoatScripts,
    [string] $CoatDir,
    [switch] $BlenderOnly,
    [switch] $CoatOnly,
    [switch] $Uninstall
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $MyInvocation.MyCommand.Path

function Find-Newest {
    # newest path matching a wildcard, or $null
    param([string[]] $Patterns)
    foreach ($pattern in $Patterns) {
        $hits = @(Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue |
                  Sort-Object -Property Name | Select-Object -Last 1)
        if ($hits.Count -gt 0) { return $hits[0].FullName }
    }
    return $null
}

function Get-BlenderAddons {
    if ($BlenderAddons) { return $BlenderAddons }
    if ($env:BLENDER_ADDON_DIR) { return $env:BLENDER_ADDON_DIR }
    $root = if ($env:BLENDER_CONFIG_DIR) { $env:BLENDER_CONFIG_DIR }
            else { Join-Path $env:APPDATA 'Blender Foundation\Blender' }
    # The leaf names are all 'addons'; compare the version directory instead.
    $versions = @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match '^\d+\.\d+(\.\d+)?$' -and
            (Test-Path -LiteralPath (Join-Path $_.FullName 'scripts\addons') -PathType Container)
        } |
        Sort-Object -Property @{Expression = { [version]$_.Name }} -Descending)
    if ($versions.Count -gt 0) {
        return Join-Path $versions[0].FullName 'scripts\addons'
    }
    return $null
}

function Get-DocumentsDir {
    # Windows' own Documents folder.  %USERPROFILE%\Documents is only a guess, and
    # a machine that redirects Documents to OneDrive keeps 3D-Coat's data - and its
    # bundled Python - there instead.
    if ($env:COATLINK_DOCS) { return $env:COATLINK_DOCS }
    $candidates = @()
    $shell = [Environment]::GetFolderPath('MyDocuments')
    if ($shell) { $candidates += $shell }
    if ($env:USERPROFILE) { $candidates += (Join-Path $env:USERPROFILE 'Documents') }
    foreach ($var in 'OneDrive', 'OneDriveCommercial', 'OneDriveConsumer') {
        $base = [Environment]::GetEnvironmentVariable($var)
        if ($base) { $candidates += (Join-Path $base 'Documents'); $candidates += $base }
    }
    foreach ($path in $candidates) {
        if (Test-Path (Join-Path $path '3DCoat')) { return $path }
    }
    return $candidates[0]
}

function Get-CoatPython {
    # 3D-Coat ships its own Python folder: using it means nothing has to be installed
    if ($env:COATLINK_PYTHON -and (Test-Path $env:COATLINK_PYTHON)) { return $env:COATLINK_PYTHON }
    if ($env:COAT_PYTHON -and (Test-Path -LiteralPath $env:COAT_PYTHON)) { return $env:COAT_PYTHON }
    $patterns = @()
    # the folder is named after the version on recent builds (3DCoat2025, 3DCoat2026)
    foreach ($dir in @((Get-DocumentsDir), (Join-Path $env:USERPROFILE 'Documents'))) {
        if ($dir) { $patterns += (Join-Path $dir '3DCoat*\python-*\python.exe') }
    }
    foreach ($var in 'OneDrive', 'OneDriveCommercial', 'OneDriveConsumer') {
        $base = [Environment]::GetEnvironmentVariable($var)
        if ($base) { $patterns += (Join-Path $base 'Documents\3DCoat*\python-*\python.exe') }
    }
    $bundled = Find-Newest @($patterns)
    if ($bundled) { return $bundled }
    # A python on PATH may be the Windows Store stub, which opens the Store and
    # runs nothing - that is not an interpreter, and picking it would make the
    # installer look like it did nothing at all.
    foreach ($name in 'python', 'py', 'python3') {
        $found = Get-Command $name -ErrorAction SilentlyContinue
        if ($found -and $found.Source -and $found.Source -notlike '*\WindowsApps\*') { return $found.Source }
    }
    return $null
}

if ($CoatOnly -and $BlenderOnly) {
    throw 'Choose one install target or omit both switches.'
}
$installer = Join-Path $Repo 'coat_side\CoatLinkInstall.py'
$python = Get-CoatPython
if (-not $python) { throw 'No Python found. Start 3D-Coat once or specify COATLINK_PYTHON.' }
$installerArgs = @($installer)
if (-not $CoatOnly) {
    $addons = Get-BlenderAddons
    if (-not $addons) { throw 'Pass an existing Blender configuration using -BlenderAddons.' }
    $installerArgs += @('--addons', $addons)
}
if ($BlenderOnly) {
    $installerArgs += '--blender-only'
} else {
    $scripts = if ($CoatScripts) { $CoatScripts } else { $env:COAT_SCRIPTS_DIR }
    if ($scripts) { $installerArgs += @('--scripts', $scripts) }
    if ($CoatDir) { $installerArgs += @('--coat', $CoatDir) }
}
if ($Uninstall) { $installerArgs += '--uninstall' }
& $python @installerArgs
exit $LASTEXITCODE
