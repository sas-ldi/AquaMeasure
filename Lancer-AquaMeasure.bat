@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Environnement Python absent. Suivez la rubrique Lancer depuis les sources du README.
  pause
  exit /b 1
)
REM Controle rapide des composants (moins d'une seconde quand tout est la).
REM S'il manque un paquet, pip l'installe et sa sortie complete va dans
REM logs\installation-moteurs.log ; en cas d'echec, un message en francais
REM le dit (console, journal, fenetre) et l'application demarre quand meme.
".venv\Scripts\python.exe" "scripts\verifier_moteurs.py"
if errorlevel 1 (
  echo.
  echo Installation incomplete : detail dans "%CD%\logs\installation-moteurs.log"
  echo AquaMeasure demarre quand meme.
  echo.
)
".venv\Scripts\python.exe" "src\interface\main.py"
if errorlevel 1 pause
endlocal
