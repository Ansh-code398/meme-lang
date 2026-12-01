$ErrorActionPreference = 'Stop'
$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExePath = Join-Path $Dir 'memecraft.exe'
$IcoPath = Join-Path $Dir 'memecraft.ico'
$Wsh = New-Object -ComObject WScript.Shell
foreach ($Folder in @($Wsh.SpecialFolders('Desktop'), $Wsh.SpecialFolders('Programs'))) {
    if ($Folder -and (Test-Path $Folder)) {
        $Sc = $Wsh.CreateShortcut((Join-Path $Folder 'MEMEcraft.lnk'))
        $Sc.TargetPath = $ExePath
        $Sc.WorkingDirectory = $Dir
        $Sc.IconLocation = "$IcoPath,0"
        $Sc.Description = 'MEMEcraft — Procedural 3D Voxel Sandbox & Survival World in 100% Pure MEMElang'
        $Sc.Save()
    }
}
