# Install corne-hostinfo on Windows: runs hidden at logon (Startup folder shortcut).
# Run from PowerShell:  powershell -ExecutionPolicy Bypass -File install\windows\install.ps1
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$app  = Join-Path $env:LOCALAPPDATA "corne-hostinfo"

$py = Get-Command py -ErrorAction SilentlyContinue
if ($py) { $pyArgs = @("-3") } else {
    $py = Get-Command python -ErrorAction SilentlyContinue; $pyArgs = @()
    if (-not $py) { throw "Python 3 not found. Install it: winget install Python.Python.3.13" }
}
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    Write-Warning "GitHub CLI not found. Install it (winget install GitHub.cli) and run 'gh auth login'."
}

New-Item -ItemType Directory -Force $app | Out-Null
& $py.Source @pyArgs -m venv (Join-Path $app "venv")
$venvPy = Join-Path $app "venv\Scripts\python.exe"
& $venvPy -m pip install --quiet --disable-pip-version-check --upgrade -r (Join-Path $root "host\requirements.txt")
Copy-Item (Join-Path $root "host\corne_hostinfo.py") $app -Force

# pythonw = no console window
$pythonw = Join-Path $app "venv\Scripts\pythonw.exe"
$script  = Join-Path $app "corne_hostinfo.py"
$lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "corne-hostinfo.lnk"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = $pythonw
$s.Arguments = "-I `"$script`""
$s.WorkingDirectory = $app
$s.Save()

# (re)start it now
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like "*corne_hostinfo.py*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Process -FilePath $pythonw -ArgumentList "-I", "`"$script`"" -WorkingDirectory $app

Write-Host "Done. It starts automatically at logon."
Write-Host "Test in a console:  & '$venvPy' '$script' --list"
Write-Host "Uninstall: delete '$lnk' and '$app'"
