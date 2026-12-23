# Kaynnistaa LakeusBotin ja nostaa sen uudelleen, kun se sammuu (ajastettu tehtava LakeusBotti).
# Kopioidaan kansioon scripts\, ks. README.md, kohta "Windows-kone".
# Tiedostossa ei ole a- ja o-pisteita, koska Windows PowerShell 5.1 lukee ne vaarin ilman BOM-merkkia.
$ErrorActionPreference = 'Continue'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$Log = Join-Path $PSScriptRoot 'supervisor.log'

# Botti tietaa taman muuttujan perusteella, etta skripti kaynnistaa sen uudelleen.
# Silloin /botti ei kaynnista uutta kopiota itse, vaan sammuu koodilla 75.
$RestartCode = 75

if (!(Test-Path $Python)) {
    Add-Content $Log "[$(Get-Date)] ERROR: Python executable not found."
    exit 1
}

while ($true) {
    Add-Content $Log "[$(Get-Date)] Starting LakeusBotti."

    try {
        Set-Location $ProjectRoot
        $env:LAKEUSBOT_SUPERVISOR = '1'
        & $Python -m lakeusbot *>> $Log
        $ExitCode = $LASTEXITCODE
    }
    catch {
        Add-Content $Log "[$(Get-Date)] ERROR: $_"
        $ExitCode = 1
    }
    finally {
        Remove-Item Env:LAKEUSBOT_SUPERVISOR -ErrorAction SilentlyContinue
    }

    if ($ExitCode -eq $RestartCode) {
        Add-Content $Log "[$(Get-Date)] Restart requested."
        continue
    }
    Add-Content $Log "[$(Get-Date)] Bot stopped. Exit code: $ExitCode. Restarting in 60 seconds."
    Start-Sleep -Seconds 60
}
