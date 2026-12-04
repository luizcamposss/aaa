# Cria o atalho "Mesa Ajustavel" na area de trabalho, apontando para iniciar.bat
$ErrorActionPreference = "Stop"
$pc = $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")   # funciona com area de trabalho no OneDrive
$lnk = Join-Path $desktop "Mesa Ajustavel.lnk"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = Join-Path $pc "iniciar.bat"
$s.WorkingDirectory = $pc
$s.IconLocation = "$env:SystemRoot\System32\shell32.dll,15"
$s.Description = "Mesa ajustavel por visao computacional"
$s.Save()
Write-Host "  atalho criado: $lnk"
