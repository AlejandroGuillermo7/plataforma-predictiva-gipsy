"""
exportar_mysql.py
-----------------
Genera sql/gipsy_db_mysql.sql: la estructura completa de gipsy_db (16 tablas,
llaves, restricciones, índices y vistas) con todos los datos que tenga la
plataforma. Sirve para importarlo en phpMyAdmin (XAMPP) o MySQL Workbench.

La estructura se toma de los modelos (app/models.py), así que siempre
coincide con lo que usa el sistema. Los datos se leen de la base configurada
(SQLite por defecto, o la de DATABASE_URL).

Uso:
    python exportar_mysql.py
Después, en phpMyAdmin: pestaña Importar > elegir el archivo > Importar.
"""

import os
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateIndex, CreateTable

from app import create_app, db

DESTINO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sql", "gipsy_db_mysql.sql")

ENCABEZADO = """-- =============================================================
-- Base de datos: gipsy_db (MySQL 8 / MariaDB 10.4+ de XAMPP)
-- Plataforma de Análisis Predictivo Gipsy - Equipo 4, ITO
-- Generado el {fecha} con exportar_mysql.py
-- Contiene DATOS DE EJEMPLO generados por seed.py (no son ventas reales).
-- phpMyAdmin: Importar > elegir este archivo > Importar.
-- =============================================================
SET NAMES utf8mb4;
DROP DATABASE IF EXISTS gipsy_db;
CREATE DATABASE gipsy_db CHARACTER SET utf8mb4 COLLATE utf8mb4_spanish_ci;
USE gipsy_db;
"""

from app.vistas_sql import VISTAS  # noqa: E402



def valor_sql(v) -> str:
    """Convierte un valor de Python a su representación en SQL."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float, Decimal)):
        return str(v)
    if isinstance(v, datetime):
        v = v.strftime("%Y-%m-%d %H:%M:%S")
    elif isinstance(v, date):
        v = v.isoformat()
    texto = str(v).replace("\\", "\\\\").replace("'", "''")
    return f"'{texto}'"


def main():
    app = create_app()
    dialecto = mysql.dialect()
    os.makedirs(os.path.dirname(DESTINO), exist_ok=True)
    with app.app_context(), open(DESTINO, "w", encoding="utf-8") as sql:
        sql.write(ENCABEZADO.format(fecha=datetime.now().strftime("%d/%m/%Y %H:%M")))
        tablas = db.metadata.sorted_tables  # primero las tablas de las que dependen las demás
        for tabla in tablas:
            ddl = str(CreateTable(tabla).compile(dialect=dialecto)).strip()
            sql.write(f"\n{ddl} ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_spanish_ci;\n")
        sql.write("\nCREATE INDEX idx_venta_fecha ON venta(fecha);\n")
        sql.write("CREATE INDEX idx_prediccion_periodo ON prediccion(periodo_inicio, periodo_fin);\n")
        sql.write("CREATE INDEX idx_notificacion_usuario ON notificacion(id_usuario, leida);\n")
        for tabla in tablas:
            for indice in tabla.indexes:
                sql.write(str(CreateIndex(indice).compile(dialect=dialecto)) + ";\n")

        sql.write("\n-- ------------------------- DATOS -------------------------\n")
        sql.write("SET FOREIGN_KEY_CHECKS = 0;\n")
        total = 0
        for tabla in tablas:
            filas = db.session.execute(tabla.select()).fetchall()
            if not filas:
                continue
            columnas = ", ".join(c.name for c in tabla.columns)
            sql.write(f"\n-- {tabla.name}: {len(filas)} registros\n")
            for i in range(0, len(filas), 500):
                bloque = filas[i:i + 500]
                valores = ",\n".join("(" + ", ".join(valor_sql(v) for v in fila) + ")" for fila in bloque)
                sql.write(f"INSERT INTO {tabla.name} ({columnas}) VALUES\n{valores};\n")
            total += len(filas)
        sql.write("SET FOREIGN_KEY_CHECKS = 1;\n")
        sql.write(VISTAS)
    print(f"Listo: {DESTINO} ({len(tablas)} tablas, {total} registros)")


if __name__ == "__main__":
    main()
