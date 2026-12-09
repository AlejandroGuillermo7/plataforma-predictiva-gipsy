"""
Plataforma de Análisis Predictivo Gipsy
---------------------------------------
Fábrica de la aplicación Flask. Configura la base de datos, el inicio de
sesión y registra los módulos (blueprints) del sistema.

Base de datos:
    Por defecto usa SQLite (archivo instance/gipsy.db) para que el sistema
    funcione sin instalar nada. Para usar MySQL/MariaDB de XAMPP, definir la
    variable de entorno (usuario root sin contraseña, como viene XAMPP):
        DATABASE_URL=mysql+pymysql://root:@localhost:3306/gipsy_db?charset=utf8mb4
    Los archivos xampp_crear_bd.bat y xampp_iniciar.bat ya la definen.
"""

import os

from flask import Flask
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
login_manager = LoginManager()


def create_app(config: dict | None = None) -> Flask:
    """Crea y configura la aplicación."""
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "cambiar-esta-clave-en-produccion"),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "gipsy.db")
        ),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,  # archivos de hasta 10 MB
    )
    if config:
        app.config.update(config)
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("mysql"):
        # MySQL cierra conexiones inactivas; se revisan antes de usarlas
        app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {"pool_pre_ping": True, "pool_recycle": 280})

    from . import models  # noqa: F401  (registra las tablas)

    db.init_app(app)
    with app.app_context():
        db.create_all()
        if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
            try:
                columnas = {fila[1] for fila in db.session.execute(db.text("PRAGMA table_info(compra)")).fetchall()}
                nuevas = {
                    "subtotal": "NUMERIC(10, 2) NOT NULL DEFAULT 0",
                    "descuento": "NUMERIC(10, 2) NOT NULL DEFAULT 0",
                    "tipo_descuento": "VARCHAR(30) NOT NULL DEFAULT 'Sin descuento'",
                }
                for nombre, definicion in nuevas.items():
                    if nombre not in columnas:
                        db.session.execute(db.text(f"ALTER TABLE compra ADD COLUMN {nombre} {definicion}"))
                db.session.execute(db.text("UPDATE compra SET subtotal = total WHERE subtotal = 0 AND total IS NOT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()

    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Inicia sesión para continuar."

    from .auth import bp as auth_bp
    from .views import bp as views_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(views_bp)

    @app.template_filter("dinero")
    def dinero(valor):
        return f"${float(valor or 0):,.2f}"

    return app


def asegurar_base_mysql(url: str) -> None:
    """Crea la base de datos en MySQL/MariaDB (XAMPP) si todavía no existe."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    datos = make_url(url)
    if not datos.drivername.startswith("mysql") or not datos.database:
        return
    servidor = create_engine(datos.set(database=""))
    with servidor.connect() as con:
        con.execute(text(f"CREATE DATABASE IF NOT EXISTS `{datos.database}` "
                         "CHARACTER SET utf8mb4 COLLATE utf8mb4_spanish_ci"))
    servidor.dispose()
