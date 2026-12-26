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

function Get-BlenderAddons {
    if ($BlenderAddons) { return $BlenderAddons }
    if ($env:BLENDER_ADDON_DIR) { return $env:BLENDER_ADDON_DIR }
    $root = if ($env:BLENDER_CONFIG_DIR) { $env:BLENDER_CONFIG_DIR }
            else { Join-Path $env:APPDATA 'Blender Foundation\Blender' }
    # The leaf names are all 'addons'; compare the version directory instead.
    $versions = @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match '^\d+\.\d+(\.\d+)?$' -and
            ((Test-Path -LiteralPath (Join-Path $_.FullName 'config') -PathType Container) -or
             (Test-Path -LiteralPath (Join-Path $_.FullName 'scripts\addons') -PathType Container))
        } |
        Sort-Object -Property @{Expression = { [version]$_.Name }} -Descending)
    if ($versions.Count -gt 0) {
        return Join-Path $versions[0].FullName 'scripts\addons'
    }
    return $null
}

function Get-CoatPythonInFolder {
    param([string] $Folder)
    $runtimes = Get-ChildItem -LiteralPath $Folder -Filter 'python-*' -Directory -ErrorAction SilentlyContinue |
        Sort-Object -Property @{Expression = {
            if ($_.Name -match '^python-(\d+\.\d+(?:\.\d+)?)') { [version]$Matches[1] }
            else { [version]'0.0' }
        }} -Descending
    foreach ($runtime in $runtimes) {
        $binary = Join-Path $runtime.FullName 'python.exe'
        if (Test-Path -LiteralPath $binary -PathType Leaf) { return $binary }
    }
}

function Get-CoatPython {
    foreach ($candidate in @($env:COATLINK_PYTHON, $env:COAT_PYTHON)) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) { return $candidate }
    }
    if ($env:COAT_FILES_PATH) {
        $custom = Get-CoatPythonInFolder $env:COAT_FILES_PATH
        if ($custom) { return $custom }
    }
    $folders = @($env:COATLINK_DOCS, [Environment]::GetFolderPath('MyDocuments'))
    if ($env:USERPROFILE) { $folders += (Join-Path $env:USERPROFILE 'Documents') }
    foreach ($base in @($env:OneDrive, $env:OneDriveCommercial, $env:OneDriveConsumer)) {
        if ($base) { $folders += (Join-Path $base 'Documents'); $folders += $base }
    }
    foreach ($root in $folders) {
        if (-not $root) { continue }
        # Compare data and interpreter folders. Every candidate has the same leaf name.
        $versions = Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '^3D-?Coat' } |
            Sort-Object -Property @{Expression = {
                if ($_.Name -match '^3D-?Coat-?(\d+)') { [int]$Matches[1] } else { 0 }
            }} -Descending
        foreach ($version in $versions) {
            $binary = Get-CoatPythonInFolder $version.FullName
            if ($binary) { return $binary }
        }
    }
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
