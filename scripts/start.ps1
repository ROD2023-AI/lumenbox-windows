$ErrorActionPreference = "Stop"
try {
  [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
  $OutputEncoding = [Console]::OutputEncoding
} catch {}

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Here
Set-Location -LiteralPath $Root
$Url = "http://127.0.0.1:8787"
$OutLog = Join-Path $Root "lumenbox.out.log"
$ErrLog = Join-Path $Root "lumenbox.err.log"

function Find-Python {
  $fixed = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
  if (Test-Path -LiteralPath $fixed) { return @{ File = $fixed; Args = @() } }
  foreach ($c in @(
    @{ File = "py"; Args = @("-3") },
    @{ File = "python"; Args = @() }
  )) {
    $cmd = Get-Command $c.File -ErrorAction SilentlyContinue
    if (-not $cmd) { continue }
    if ([string]$cmd.Source -match "WindowsApps") { continue }
    try {
      $ver = & $c.File @($c.Args + @("-c", "import sys; print(sys.version_info.major)"))
      if ($LASTEXITCODE -eq 0 -and $ver) { return $c }
    } catch {}
  }
  throw "Python 3 not found. Install from python.org and check Add python.exe to PATH."
}

function Test-Up {
  try {
    $r = Invoke-WebRequest -Uri "$Url/api/health" -UseBasicParsing -TimeoutSec 2
    return $r.StatusCode -lt 400
  } catch { return $false }
}

try {
  $py = Find-Python
  $VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
  if (-not (Test-Path -LiteralPath $VenvPy)) {
    Write-Host "Creating .venv ..."
    & $py.File @($py.Args + @("-m", "venv", ".venv"))
  }
  $needInstall = $true
  try {
    & $VenvPy -c "import uvicorn, fastapi, yt_dlp" | Out-Null
    if ($LASTEXITCODE -eq 0) { $needInstall = $false }
  } catch { $needInstall = $true }
  if ($needInstall) {
    Write-Host "Installing packages (first run can take a few minutes) ..."
    & $VenvPy -m pip install --upgrade pip
    & $VenvPy -m pip install -r requirements.txt
    & $VenvPy -m pip install -U yt-dlp
  }

  if (-not (Test-Up)) {
    Write-Host "Starting Lumenbox on $Url"
    $proc = Start-Process -FilePath $VenvPy -ArgumentList @("-m","uvicorn","app:app","--host","127.0.0.1","--port","8787") -WorkingDirectory $Root -PassThru -WindowStyle Minimized -RedirectStandardOutput $OutLog -RedirectStandardError $ErrLog
    $ok = $false
    for ($i = 0; $i -lt 60; $i++) {
      if (Test-Up) { $ok = $true; break }
      if ($proc.HasExited) { break }
      Start-Sleep -Milliseconds 500
    }
    if (-not $ok) {
      Write-Host "Server failed to start. Last log:"
      if (Test-Path -LiteralPath $ErrLog) { Get-Content -LiteralPath $ErrLog -Tail 40 } elseif (Test-Path -LiteralPath $OutLog) { Get-Content -LiteralPath $OutLog -Tail 40 }
      throw "Could not start $Url"
    }
  }

  Write-Host "Opening $Url"
  Start-Process $Url
  Write-Host "Leave this window open. Close it when you are done."
  if ($proc) { Wait-Process -Id $proc.Id }
} catch {
  Write-Host $_
  Write-Host "Press Enter to close..."
  [void][Console]::ReadLine()
  exit 1
}
