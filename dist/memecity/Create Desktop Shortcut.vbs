Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
exePath = dir & "\memecity.exe"
icoPath = dir & "\memecity.ico"
Sub MakeShortcut(linkPath)
  Set sc = shell.CreateShortcut(linkPath)
  sc.TargetPath = exePath
  sc.WorkingDirectory = dir
  sc.IconLocation = icoPath & ",0"
  sc.Description = "MEME City (Mumbai Edition) — Open-World 3D Car Action, Naka Bandi Police Chases & Indian Meme Missions in Pure MEMElang"
  sc.Save
End Sub
MakeShortcut shell.SpecialFolders("Desktop") & "\MEME City.lnk"
MakeShortcut shell.SpecialFolders("Programs") & "\MEME City.lnk"
