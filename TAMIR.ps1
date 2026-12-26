# Calistirma izni hatasi alirsan:  powershell -ExecutionPolicy Bypass -File .\TAMIR.ps1
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Host "===== MC Launcher TAMIR =====" -ForegroundColor Cyan
& (Join-Path $PSScriptRoot "mcl.ps1") doctor --fix
Read-Host "Bitti. Cikmak icin Enter"
