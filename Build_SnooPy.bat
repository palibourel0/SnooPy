@echo off
rem Construit une version autonome de SnooPy (sans Python ni conda sur le poste cible) :
rem   dist\SnooPy-<version>\SnooPy.exe   et   dist\SnooPy-<version>-win64.zip
rem Necessite PyInstaller dans l'environnement "pysleep" :
rem   conda install -n pysleep -c conda-forge pyinstaller
setlocal
cd /d "%~dp0"

set "PY="
if defined SNOOPY_PYTHON if exist "%SNOOPY_PYTHON%" set "PY=%SNOOPY_PYTHON%"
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
    echo Environnement "pysleep" introuvable ^(voir SnooPy.bat^).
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

rem umap-learn (scorage non supervise, reduction UMAP) : absent = la version autonome n'aurait
rem que l'ACP, sans le dire -> on s'arrete aussi
"%PY%" -c "import umap" 2>nul
if errorlevel 1 (
    echo umap-learn n'est pas installe dans l'environnement pysleep ^(scorage non supervise^).
    echo Mettez l'environnement a jour avec :
    echo     conda env update -n pysleep -f environment.yml
    pause
    exit /b 1
)

rem "call" : sinon cmd retire le 1er et le dernier guillemet de la commande (VER resterait vide)
for /f "delims=" %%v in ('call "%PY%" -c "import snoopy; print(snoopy.__version__)"') do set "VER=%%v"
if not defined VER (
    echo Impossible de lire la version de SnooPy.
    pause
    exit /b 1
)
echo === SnooPy %VER% : construction de la version autonome ===

rem la version precedente ne doit pas etre ouverte (ses fichiers seraient verrouilles)
tasklist /fi "imagename eq SnooPy.exe" 2>nul | find /i "SnooPy.exe" >nul
if not errorlevel 1 (
    echo.
    echo SnooPy.exe ^(version autonome^) est ouvert : fermez-le ^(apres Ctrl+S si besoin^),
    echo puis relancez Build_SnooPy.bat.
    pause
    exit /b 1
)
if exist "dist\SnooPy-%VER%" (
    rmdir /s /q "dist\SnooPy-%VER%" 2>nul
    if exist "dist\SnooPy-%VER%" (
        echo.
        echo Impossible de remplacer dist\SnooPy-%VER% : un fichier y est utilise
        echo ^(SnooPy ouvert, explorateur ou antivirus dans ce dossier^). Fermez-le puis relancez.
        pause
        exit /b 1
    )
)

rem icone de l'application (a partir du logo), si absente
if not exist "snoopy\gui\resources\snoopy.ico" "%PY%" -c "import sys; from PySide6.QtGui import QGuiApplication, QImage; app = QGuiApplication(sys.argv); img = QImage(r'snoopy\gui\resources\logo_sleeep.png'); img.scaled(256, 256).save(r'snoopy\gui\resources\snoopy.ico')"

rem manuel PDF a jour (docs\MANUAL.md -> docs\MANUAL.pdf), inclus dans la version autonome
"%PY%" tools\build_manual.py
if errorlevel 1 (
    echo Echec de la generation du manuel ^(docs\MANUAL.pdf^).
    pause
    exit /b 1
)

"%PY%" -m PyInstaller --noconfirm --clean snoopy.spec
if errorlevel 1 (
    echo.
    echo ECHEC de la construction : voir les messages ci-dessus.
    pause
    exit /b 1
)

echo Creation de l'archive...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\SnooPy-%VER%' -DestinationPath 'dist\SnooPy-%VER%-win64.zip' -Force"

echo.
echo Termine :
echo     dist\SnooPy-%VER%\SnooPy.exe
echo     dist\SnooPy-%VER%-win64.zip   ^(a copier sur un autre PC, a decompresser^)
pause
