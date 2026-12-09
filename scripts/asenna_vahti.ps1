# Asentaa LakeusBotin vahdin Windowsin Tehtävien ajoitukseen.
#
# Aja kerran PowerShellissä botin kansiossa:
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\asenna_vahti.ps1
#
# Luo tehtävän "LakeusBotti", joka käynnistää scripts\vahti.ps1:n piilossa, kun kirjaudut
# Windowsiin, ja käynnistää sen uudelleen minuutin päästä, jos vahti itse sammuu.
# Vahti taas käynnistää botin aina uudelleen, jos botti sammuu.
# Asennus pysäyttää vanhan, käsin käynnistetyn run_lakeusbot.ps1-vahdin, ja käynnistää uuden heti.
# Poisto: Unregister-ScheduledTask -TaskName LakeusBotti -Confirm:$false

$ErrorActionPreference = "Stop"
$name = "LakeusBotti"
$vahti = Join-Path $PSScriptRoot "vahti.ps1"
$repo = Split-Path -Parent $PSScriptRoot

# Vanhat vahdit pois, ettei botilla ole kahta käynnistäjää.
Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pwsh.exe'" |
    Where-Object { $_.CommandLine -match 'run_lakeusbot\.ps1|scripts\\vahti\.ps1' -and $_.ProcessId -ne $PID } |
    ForEach-Object { Write-Host "Pysäytetään vanha vahti (PID $($_.ProcessId))"; Stop-Process -Id $_.ProcessId -Force }

$action = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $repo `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$vahti`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Description "Pitää LakeusBotin käynnissä (scripts\vahti.ps1)" -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host "Valmis: tehtävä '$name' asennettu ja käynnistetty. Botti käynnistyy myös jokaisen kirjautumisen jälkeen."
Write-Host "Tila: Get-ScheduledTask -TaskName $name | Select State"
