@echo off
REM Run the SEO Monitor on this Windows computer.
REM Set these two before running (or edit the defaults below):
REM   GOOGLE_APPLICATION_CREDENTIALS = path to the service-account JSON key file
REM   BINAYTARA_DATA_DIR             = folder for the saved Google answers
REM First time only:  py -3.11 -m venv .venv  &&  .venv\Scripts\pip install -r requirements.txt
cd /d "%~dp0"
if "%BINAYTARA_DATA_DIR%"=="" set "BINAYTARA_DATA_DIR=%~dp0.data_cache"
if not exist ".venv\Scripts\streamlit.exe" (
  echo Install first:  py -3.11 -m venv .venv  then  .venv\Scripts\pip install -r requirements.txt
  pause & exit /b 1
)
".venv\Scripts\streamlit.exe" run app.py
