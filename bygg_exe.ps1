# Bygger dist\BluOS-volum.exe (én fil, uten konsollvindu) og installerer den for denne brukeren.
# Krever: pip install pystray pywebview pyinstaller
# Kjør fra repo-mappen:  .\bygg_exe.ps1   (legg til -Installer:$false for bare å bygge)
param([bool]$Installer = $true)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

python -c "import sys, pathlib; sys.path.insert(0, r'$root'); import ikon; ikon.write_ico(pathlib.Path(r'$root\bygg_ikon.ico'))"
python -m PyInstaller --noconfirm --clean --onefile --windowed --name BluOS-volum `
    --icon "$root\bygg_ikon.ico" --add-data "$root\ui.html;." `
    --distpath "$root\dist" --workpath "$root\build" --specpath "$root\build" "$root\bluos_volum_app.pyw"

if ($Installer) {
    $dst = "$env:LOCALAPPDATA\Programs\BluOS-volum"
    Get-Process BluOS-volum -ErrorAction SilentlyContinue | Stop-Process -Confirm:$false
    Start-Sleep 1
    New-Item -ItemType Directory -Force $dst | Out-Null
    Copy-Item "$root\dist\BluOS-volum.exe" $dst -Force
    Start-Process "$dst\BluOS-volum.exe"
    Write-Host "Installert i $dst og startet. Ligger i Start-menyen som BluOS-volum."
}
