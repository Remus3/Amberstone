@echo off
rem Launch the Riot Commander Electron companion/overlay shell.
rem Points the bundled Electron binary at this package (same as npm start =
rem "electron ."), but with no lingering console window (start + exit).
rem The Desktop "RC Overlay" shortcut targets electron.exe directly; this .bat
rem is the terminal-friendly equivalent and the single place to add env (e.g.
rem set RC_ORIGIN=https://127.0.0.1:8888) before launch.
rem --profile dev: since the 2026-10-31 launcher cutover a checkout launch starts
rem the service host (supervisor :8888 + agents) only when a profile is named
rem (src/launcher.js hostLaunchPlan); without it the companion paints blank (s181).
start "" /d "%~dp0" "%~dp0node_modules\electron\dist\electron.exe" . --profile dev
exit
