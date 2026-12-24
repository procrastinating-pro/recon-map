; Instalator dla bieżącego użytkownika (bez uprawnień administratora).
; Dane i config.toml leżą osobno w %LOCALAPPDATA%\recon-map i przeżywają odinstalowanie.
Unicode true
!include MUI2.nsh

!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\recon-map"

Name "Recon Map"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\recon-map"
InstallDirRegKey HKCU "${KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ICON "${SRC}/recon-map.ico"
!define MUI_UNICON "${SRC}/recon-map.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\python\python.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS "-m wotmap start --pause"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${SRC}/LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Polish"

; Działający program blokuje python.exe: prosimy o zamknięcie, zanim cokolwiek usuniemy.
!macro CLOSE_APP
  retry:
    ClearErrors
    Delete "$INSTDIR\python\python.exe"
    IfErrors 0 closed
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Recon Map jest uruchomiony. Zamknij jego okno i spróbuj ponownie." /SD IDCANCEL IDRETRY retry
    SetErrorLevel 2
    Quit
  closed:
!macroend

; Tylko nasze podkatalogi: użytkownik mógł wskazać folder z innymi plikami.
!macro REMOVE_FILES
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\site-packages"
  RMDir /r "$INSTDIR\app\wotmap"
  RMDir "$INSTDIR\app"
!macroend

Section
  !insertmacro CLOSE_APP
  !insertmacro REMOVE_FILES
  SetOutPath "$INSTDIR"
  File /r "${SRC}/python"
  File /r "${SRC}/site-packages"
  File /r "${SRC}/app"
  File "${SRC}/LICENSE" "${SRC}/README.md" "${SRC}/config.example.toml" "${SRC}/recon-map.cmd" "${SRC}/recon-map.ico"
  WriteUninstaller "$INSTDIR\uninstall.exe"

  CreateShortcut "$SMPROGRAMS\Recon Map.lnk" "$INSTDIR\python\python.exe" "-m wotmap start --pause" "$INSTDIR\recon-map.ico"
  CreateShortcut "$DESKTOP\Recon Map.lnk" "$INSTDIR\python\python.exe" "-m wotmap start --pause" "$INSTDIR\recon-map.ico"

  WriteRegStr HKCU "${KEY}" "DisplayName" "Recon Map"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\recon-map.ico"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  !insertmacro CLOSE_APP
  !insertmacro REMOVE_FILES
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\config.example.toml"
  Delete "$INSTDIR\recon-map.cmd"
  Delete "$INSTDIR\recon-map.ico"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\Recon Map.lnk"
  Delete "$DESKTOP\Recon Map.lnk"
  DeleteRegKey HKCU "${KEY}"
SectionEnd
