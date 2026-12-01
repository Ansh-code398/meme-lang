Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
exePath = dir & "\memecraft.exe"
icoPath = dir & "\memecraft.ico"
Sub MakeShortcut(linkPath)
  Set sc = shell.CreateShortcut(linkPath)
  sc.TargetPath = exePath
  sc.WorkingDirectory = dir
  sc.IconLocation = icoPath & ",0"
  sc.Description = "MEMEcraft — Procedural 3D Voxel Sandbox & Survival World in 100% Pure MEMElang"
  sc.Save
End Sub
MakeShortcut shell.SpecialFolders("Desktop") & "\MEMEcraft.lnk"
MakeShortcut shell.SpecialFolders("Programs") & "\MEMEcraft.lnk"
