# Середовище збирання прошивки панелі на Windows 10/11.
#   powershell -ExecutionPolicy Bypass -File tools\setup\install_windows.ps1
# Python 3.12: winget install Python.Python.3.12  (або з https://www.python.org/downloads/windows/, галочка «Add to PATH»)
# Шлях до теки проєкту — без кирилиці й пробілів (напр. C:\src\ha-panel-es3c28p): інструменти збирання ESP-IDF
# на Windows не люблять інших символів у шляху. Довгі шляхи: увімкніть LongPathsEnabled (нижче).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")
$py = $null
foreach ($v in @("3.12", "3.13", "3.11")) {
  try { & py -$v -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break } } catch {}
}
if (-not $py) {
  Write-Host "Не знайдено Python 3.11–3.13. Поставте: winget install Python.Python.3.12"
  exit 1
}
Write-Host "Python: $($py -join ' ')"
& $py[0] $py[1] tools\setup\setup_env.py @args
# Довгі шляхи (ESP-IDF створює глибокі теки збирання) — потрібні права адміністратора:
#   New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force
# USB: драйвер Windows 10/11 ставить сам (USB Serial/JTAG ESP32-S3 → порт COM…).
