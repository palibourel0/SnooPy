@echo off
rem Construit une version autonome de PySleep (sans Python ni conda sur le poste cible) :
rem   dist\PySleep-<version>\PySleep.exe   et   dist\PySleep-<version>-win64.zip
rem Necessite PyInstaller dans l'environnement "pysleep" :
rem   conda install -n pysleep -c conda-forge pyinstaller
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
    echo Environnement "pysleep" introuvable ^(voir PySleep.bat^).
    pause
    exit /b 1
)

"%PY%" -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo PyInstaller n'est pas installe dans l'environnement pysleep. Installez-le avec :
    echo     conda install -n pysleep -c conda-forge pyinstaller
    pause
    exit /b 1
)

rem scikit-learn (scorage automatique, micro-eveils) : absent de l'environnement = absent de la
rem version autonome, sans message de PyInstaller -> on s'arrete ici
"%PY%" -c "import sklearn.ensemble" 2>nul
if errorlevel 1 (
    echo scikit-learn n'est pas installe dans l'environnement pysleep ^(scorage automatique,
    echo micro-eveils^). Mettez l'environnement a jour avec :
    echo     conda env update -n pysleep -f environment.yml
    pause
    exit /b 1
)

rem "call" : sinon cmd retire le 1er et le dernier guillemet de la commande (VER resterait vide)
for /f "delims=" %%v in ('call "%PY%" -c "import pysleep; print(pysleep.__version__)"') do set "VER=%%v"
if not defined VER (
    echo Impossible de lire la version de PySleep.
    pause
    exit /b 1
)
echo === PySleep %VER% : construction de la version autonome ===

rem la version precedente ne doit pas etre ouverte (ses fichiers seraient verrouilles)
tasklist /fi "imagename eq PySleep.exe" 2>nul | find /i "PySleep.exe" >nul
if not errorlevel 1 (
    echo.
    echo PySleep.exe ^(version autonome^) est ouvert : fermez-le ^(apres Ctrl+S si besoin^),
    echo puis relancez Build_PySleep.bat.
    pause
    exit /b 1
)
if exist "dist\PySleep-%VER%" (
    rmdir /s /q "dist\PySleep-%VER%" 2>nul
    if exist "dist\PySleep-%VER%" (
        echo.
        echo Impossible de remplacer dist\PySleep-%VER% : un fichier y est utilise
        echo ^(PySleep ouvert, explorateur ou antivirus dans ce dossier^). Fermez-le puis relancez.
        pause
        exit /b 1
    )
)

rem icone de l'application (a partir du logo), si absente
if not exist "pysleep\gui\resources\pysleep.ico" "%PY%" -c "import sys; from PySide6.QtGui import QGuiApplication, QImage; app = QGuiApplication(sys.argv); img = QImage(r'pysleep\gui\resources\logo_sleeep.png'); img.scaled(256, 256).save(r'pysleep\gui\resources\pysleep.ico')"

rem manuel PDF a jour (docs\MANUAL.md -> docs\MANUAL.pdf), inclus dans la version autonome
"%PY%" tools\build_manual.py
if errorlevel 1 (
    echo Echec de la generation du manuel ^(docs\MANUAL.pdf^).
    pause
    exit /b 1
)

"%PY%" -m PyInstaller --noconfirm --clean pysleep.spec
if errorlevel 1 (
    echo.
    echo ECHEC de la construction : voir les messages ci-dessus.
    pause
    exit /b 1
)

echo Creation de l'archive...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\PySleep-%VER%' -DestinationPath 'dist\PySleep-%VER%-win64.zip' -Force"

echo.
echo Termine :
echo     dist\PySleep-%VER%\PySleep.exe
echo     dist\PySleep-%VER%-win64.zip   ^(a copier sur un autre PC, a decompresser^)
pause
