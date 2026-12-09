# LakeusBotin vahti: pitää botin käynnissä.
#
# Käynnistää botin ja, jos botti sammuu (kaatuminen tai /botti-uudelleenkäynnistys),
# käynnistää sen 10 sekunnin päästä uudelleen. Ajetaan piilossa Windowsin Tehtävien
# ajoituksesta (scripts/asenna_vahti.ps1), joten PowerShell-ikkunoita ei tarvitse pitää auki.
#
# Botin oma lukko estää tuplabotin: jos botti on jo käynnissä, uusi kopio odottaa enintään
# 2 minuuttia (--odota-lukkoa) ja lopettaa, ja vahti yrittää myöhemmin uudelleen.

$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

while ($true) {
    & $python -m lakeusbot --odota-lukkoa
    Start-Sleep -Seconds 10
}
