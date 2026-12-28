# PowerShell: .\mcl.ps1 doctor --fix   (exe varsa onu, yoksa python'u kullanir)
$d = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $d "MCLauncher.exe"
if (Test-Path $exe) { & $exe @args } else { python (Join-Path $d "app.py") @args }
exit $LASTEXITCODE
