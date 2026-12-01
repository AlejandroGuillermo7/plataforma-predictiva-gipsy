"""Arranca la plataforma en http://127.0.0.1:5000"""

import sys

from sqlalchemy import text

from app import create_app, db

app = create_app()


def revisar_conexion() -> None:
    """Avisa con un mensaje claro si la base de datos no responde (por ejemplo, MySQL de XAMPP apagado)."""
    url = app.config["SQLALCHEMY_DATABASE_URI"]
    try:
        with app.app_context():
            db.session.execute(text("SELECT 1 FROM usuario LIMIT 1"))
    except Exception as error:  # noqa: BLE001
        print("\nNo se pudo usar la base de datos:", url.split("@")[-1])
        if url.startswith("mysql"):
            print("- Abre el XAMPP Control Panel y da Start en MySQL.")
            print("- Si es la primera vez, ejecuta xampp_crear_bd.bat (o: python seed.py).")
        else:
            print("- Ejecuta primero: python seed.py")
        print("Detalle:", str(error).splitlines()[0])
        sys.exit(1)
    print("Base de datos:", url.split("@")[-1] if "@" in url else "SQLite (instance/gipsy.db)")


if __name__ == "__main__":
    revisar_conexion()
    app.run(debug=True)
