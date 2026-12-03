$ErrorActionPreference = 'Stop'
$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExePath = Join-Path $Dir 'memecity.exe'
$IcoPath = Join-Path $Dir 'memecity.ico'
$Wsh = New-Object -ComObject WScript.Shell
foreach ($Folder in @($Wsh.SpecialFolders('Desktop'), $Wsh.SpecialFolders('Programs'))) {
    if ($Folder -and (Test-Path $Folder)) {
        $Sc = $Wsh.CreateShortcut((Join-Path $Folder 'MEME City.lnk'))
        $Sc.TargetPath = $ExePath
        $Sc.WorkingDirectory = $Dir
        $Sc.IconLocation = "$IcoPath,0"
        $Sc.Description = 'MEME City (Mumbai Edition) — Open-World 3D Car Action, Naka Bandi Police Chases & Indian Meme Missions in Pure MEMElang'
        $Sc.Save()
    }
}
