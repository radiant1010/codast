; The installer keeps a copy of itself for an automatic updater, which CODAST does not have.
!macro customInstall
  Delete "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}"
  RMDir "$LOCALAPPDATA\codast-desktop-updater"
!macroend

; Uninstalling also removes what a new installation copies or downloads again. Projects and the database in
; "workspaces" stay. An update runs this uninstaller too, always with --updated, and must keep everything.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    StrCpy $R8 0
    ${do}
      ; The server needs a moment to stop after its window closed. rd removes links without following them.
      nsExec::Exec '"$SYSDIR\cmd.exe" /d /c rd /s /q "\\?\$LOCALAPPDATA\CODAST\.venv" "\\?\$LOCALAPPDATA\CODAST\.local" "\\?\$LOCALAPPDATA\CODAST\app" "\\?\$LOCALAPPDATA\CODAST\docs"'
      Pop $R9
      ${ifNot} ${FileExists} "$LOCALAPPDATA\CODAST\.venv\*.*"
      ${andIfNot} ${FileExists} "$LOCALAPPDATA\CODAST\.local\*.*"
        ${exitDo}
      ${endIf}
      IntOp $R8 $R8 + 1
      Sleep 500
    ${loopUntil} $R8 >= 40
    Delete "$LOCALAPPDATA\CODAST\start.py"
    Delete "$LOCALAPPDATA\CODAST\codast.ps1"
    Delete "$LOCALAPPDATA\CODAST\pyproject.toml"
    Delete "$LOCALAPPDATA\CODAST\uv.lock"
    Delete "$LOCALAPPDATA\CODAST\.python-version"
    RMDir "$LOCALAPPDATA\CODAST" ; Only when nothing is left in it.
  ${endIf}
!macroend
