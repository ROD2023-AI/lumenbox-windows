$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$desk = [Environment]::GetFolderPath("Desktop")
$ws = New-Object -ComObject WScript.Shell
$path = Join-Path $desk "Lumenbox.lnk"
$sc = $ws.CreateShortcut($path)
$sc.TargetPath = "wscript.exe"
$sc.Arguments = '"' + (Join-Path $Root "open-lumenbox.vbs") + '"'
$sc.WorkingDirectory = $Root
$ico = Join-Path $Root "lumenbox.ico"
if (Test-Path -LiteralPath $ico) { $sc.IconLocation = $ico }
$sc.WindowStyle = 7
$sc.Description = "Lumenbox"
$sc.Save()
Write-Output $path
