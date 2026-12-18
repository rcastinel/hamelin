@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Installation de l'environnement Python

rem ---------------------------------------------------------------------
rem  A placer dans le dossier "windows", a cote de python.exe.
rem  Installe pip et virtualenv dans le Python portable, cree l'environnement
rem  virtuel .venv puis y installe les dependances de l'application.
rem  Necessite internet. Peut etre relance sans risque.
rem ---------------------------------------------------------------------

set "PY=%~dp0python.exe"
set "REQ=%~dp0GUI\closedLoopRequirements.txt"
set "VENV=%~dp0.venv"
set "TORCH_INDEX=https://download.pytorch.org/whl/cu132"

if not exist "%PY%" goto :nopython
if not exist "%REQ%" goto :noreq

echo.
echo [1/4] Verification de pip...
"%PY%" -m pip --version >nul 2>&1
if not errorlevel 1 goto :pipok
echo       pip est absent, installation avec get-pip.py
if not exist "%~dp0get-pip.py" goto :nogetpip
"%PY%" "%~dp0get-pip.py" --no-warn-script-location
if errorlevel 1 goto :fail
:pipok

echo.
echo [2/4] Installation de virtualenv...
"%PY%" -m pip install --upgrade virtualenv --no-warn-script-location
if errorlevel 1 goto :fail

echo.
echo [3/4] Creation de l'environnement virtuel .venv...
if not exist "%VENV%\Scripts\python.exe" goto :makevenv
"%VENV%\Scripts\python.exe" -c "import sys" >nul 2>&1
if not errorlevel 1 goto :venvok
echo       .venv inutilisable, dossier deplace ou copie d'un autre PC : il est recree.
rmdir /s /q "%VENV%"
:makevenv
"%PY%" -m virtualenv "%VENV%"
if errorlevel 1 goto :fail
goto :venvdone
:venvok
echo       .venv deja present et fonctionnel, il est conserve.
:venvdone

echo.
echo [4/4] Installation des dependances ^(torch/CUDA : plusieurs Go, patience^)...
"%VENV%\Scripts\python.exe" -m pip install -r "%REQ%" --extra-index-url %TORCH_INDEX% --no-warn-script-location
if errorlevel 1 goto :fail

echo.
echo ===== Installation terminee. =====
echo Pour lancer l'application :
echo     .venv\Scripts\python.exe GUI\main.py          ^(vraies cameras^)
echo     .venv\Scripts\python.exe GUI\main.py --fake   ^(camera simulee^)
echo.
pause
exit /b 0

:nopython
echo.
echo [ERREUR] python.exe est introuvable : placer ce script a cote de python.exe.
goto :fail

:noreq
echo.
echo [ERREUR] GUI\closedLoopRequirements.txt est introuvable.
goto :fail

:nogetpip
echo.
echo [ERREUR] get-pip.py est introuvable a cote de python.exe.
goto :fail

:fail
echo.
echo [ECHEC] L'installation s'est arretee sur une erreur ^(voir les messages ci-dessus^).
pause
exit /b 1
