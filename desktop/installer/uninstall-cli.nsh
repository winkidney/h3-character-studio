; Removes the command-line tool that Settings installed (cli-install.cjs). An upgrade also runs the old uninstaller,
; and must leave it alone. $LOCALAPPDATA follows the shell context, which a per-machine installation changes.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    ${if} $installMode == "all"
      SetShellVarContext current
    ${endif}
    ${if} ${FileExists} "$LOCALAPPDATA\Rift Frame\bin\rift-frame.cmd"
      nsExec::Exec 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$INSTDIR\resources\cli-path.ps1" remove "$LOCALAPPDATA\Rift Frame\bin"'
      Pop $R0
      Delete "$LOCALAPPDATA\Rift Frame\bin\rift-frame.cmd"
      Delete "$LOCALAPPDATA\Rift Frame\bin\rift-frame"
      RMDir "$LOCALAPPDATA\Rift Frame\bin"
      RMDir "$LOCALAPPDATA\Rift Frame"
    ${endif}
    ${if} $installMode == "all"
      SetShellVarContext all
    ${endif}
  ${endif}
!macroend
