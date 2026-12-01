@echo off
REM Crea la base gipsy_db en el MySQL de XAMPP y la llena con datos de ejemplo.
REM Antes: abrir el XAMPP Control Panel y dar Start en Apache y MySQL.
cd /d "%~dp0"
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
set DATABASE_URL=mysql+pymysql://root:@localhost:3306/gipsy_db?charset=utf8mb4
python seed.py
pause
