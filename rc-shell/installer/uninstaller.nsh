; rc-shell/installer/uninstaller.nsh
;
; The ONE NSIS include of the Amberstone installer (electron-builder.yml
; nsis.include; ADR-021 D5 / D7, s185 C38). It adds a single question to the
; uninstaller: also delete the user's Amberstone data
; (%APPDATA%\<productName>: settings, overlay layout, logs, runtime state)?
;
;   - The default answer is No (MB_DEFBUTTON2): Enter keeps the data.
;   - A silent uninstall (/S) never asks and keeps the data (/SD IDNO too).
;   - An updater-driven uninstall (electron-updater runs the old uninstaller
;     with --updated) never asks and keeps the data.
;   - deleteAppDataOnUninstall stays false, so the template deletes nothing
;     on its own.
;
; Automation switch (REL-8, ADR-021 D8, s185 C46): /DELETEDATA deletes the
; same folder WITHOUT asking, so the release-QA workflow can exercise the
; delete path silently:
;
;   "Uninstall Amberstone.exe" /S /DELETEDATA
;
; It is ignored on an updater-driven run (the data always survives an
; update). Without it nothing changes: the interactive prompt and the silent
; keep are exactly as above.
;
; Nothing here registers a start at login or boot, writes the registry, or
; touches anything outside the user's own Amberstone folders
; (rc-shell/test/launcher_wiring.test.js scans this file).
; ASCII and LF only.

!macro customUnInstall
  ${ifNot} ${isUpdated}
    Var /GLOBAL amberstoneDeleteUserData
    StrCpy $amberstoneDeleteUserData "0"
    ClearErrors
    ${GetParameters} $R0
    ${GetOptions} $R0 "/DELETEDATA" $R1
    ${ifNot} ${Errors}
      StrCpy $amberstoneDeleteUserData "1"
    ${else}
      ${ifNot} ${Silent}
        MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also delete your Amberstone settings and data?$\r$\n$\r$\nThis removes your saved settings, overlay layout and logs. Choose No to keep them for a later reinstall." /SD IDNO IDNO amberstoneKeepUserData
          StrCpy $amberstoneDeleteUserData "1"
        amberstoneKeepUserData:
      ${endIf}
    ${endIf}
    ${if} $amberstoneDeleteUserData == "1"
      ; Electron keeps user data per user, even for an all-users install.
      ${if} $installMode == "all"
        SetShellVarContext current
      ${endIf}
      RMDir /r "$APPDATA\${PRODUCT_FILENAME}"
      ${if} $installMode == "all"
        SetShellVarContext all
      ${endIf}
    ${endIf}
  ${endIf}
!macroend
