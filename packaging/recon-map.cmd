@echo off
rem Bez argumentow: wszystko naraz (start). Inne polecenia: recon-map.cmd --help
if "%~1"=="" (
    "%~dp0python\python.exe" -m wotmap start --pause
) else (
    "%~dp0python\python.exe" -m wotmap %*
)
