@echo off
rem Lance PySleep avec l'environnement conda "pysleep".
rem Glisser un .exp / .edf sur ce fichier pour l'ouvrir directement.
rem Le Python est cherché dans l'ordre : variable PYSLEEP_PYTHON, puis les
rem emplacements habituels de Miniforge / Miniconda / Anaconda.
setlocal
cd /d "%~dp0"

set "PY="
if defined PYSLEEP_PYTHON if exist "%PYSLEEP_PYTHON%" set "PY=%PYSLEEP_PYTHON%"
if not defined PY for %%D in (
    "%USERPROFILE%\.conda"
    "%LOCALAPPDATA%\miniforge3"
    "%USERPROFILE%\miniforge3"
    "%ProgramData%\miniforge3"
    "%LOCALAPPDATA%\miniconda3"
    "%USERPROFILE%\miniconda3"
    "%ProgramData%\miniconda3"
    "%USERPROFILE%\anaconda3"
    "%ProgramData%\anaconda3"
) do if not defined PY if exist "%%~D\envs\pysleep\python.exe" set "PY=%%~D\envs\pysleep\python.exe"

if not defined PY (
    echo Environnement "pysleep" introuvable.
    echo Creez-le avec :   conda env create -f environment.yml
    echo ou indiquez son Python :   set PYSLEEP_PYTHON=C:\chemin\envs\pysleep\python.exe
    pause
    exit /b 1
)
"%PY%" -m pysleep %*
