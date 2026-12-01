@echo off
REM Inicia la plataforma usando el MySQL de XAMPP (gipsy_db).
REM Antes: XAMPP Control Panel > Start en MySQL. Luego abrir http://127.0.0.1:5000
cd /d "%~dp0"
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
set DATABASE_URL=mysql+pymysql://root:@localhost:3306/gipsy_db?charset=utf8mb4
python run.py
pause
