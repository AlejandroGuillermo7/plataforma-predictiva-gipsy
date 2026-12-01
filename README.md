# Plataforma de Análisis Predictivo – Gipsy

Sistema web para apoyar las decisiones de compra e inventario de la tienda de ropa para dama **Gipsy** (Oaxaca), con base en el historial de ventas.

Proyecto integrador de **Gestión de Proyectos de Software** – Instituto Tecnológico de Oaxaca, Equipo 4.
Metodología de gestión: PRINCE2 · Modelo de desarrollo: Scrum.

## Módulos

| Módulo | Rol | Qué hace |
| --- | --- | --- |
| Inicio de sesión | Todos | Acceso con usuario y contraseña cifrada; cada rol ve solo su menú |
| Panel | Todos | Ventas del día, alertas de desabasto y prendas de baja rotación |
| Inventario | Todos (alta: administrador) | Existencias por producto, talla y color, con filtros |
| Ventas | Vendedor, gerente | Registra ventas y descuenta el stock; el gerente puede cancelar |
| Importar historial | Administrador | Carga ventas pasadas desde Excel o CSV, con limpieza y validación |
| Predicciones | Gerente | Entrena el modelo, muestra la venta estimada y cuánto comprar (ya descuenta stock y lo que viene en camino) |
| Lotes de compra | Gerente | Pedidos por lote o paquete al proveedor: Pendiente → Recibido (suma al inventario) → Pagado. Es la única vía para surtir |
| Pagos a proveedores | Gerente | Pagos totales o parciales de cada lote; al cubrir el total, el lote se cierra. Estado de cuenta por proveedor |
| Precios y ganancias | Gerente | Precio de compra, precio de venta, ganancia por pieza, margen y stock mínimo de cada prenda |
| Notificaciones | Todos | Avisos de stock bajo, desabasto previsto, lotes recibidos y pagos. Si hay avisos sin leer, el sistema obliga a verlos |
| Reportes | Gerente | Ventas, costo de lo vendido, ganancia bruta y margen por categoría; descarga en PDF |
| Usuarios | Administrador | Alta, roles y baja lógica de usuarios |

El modelo predictivo (`app/modulo_predictivo.py`) compara **regresión lineal** y **Random Forest**, elige el de menor error (MAE) y pronostica las piezas que se venderán de cada variante el mes siguiente. La cantidad sugerida es `venta estimada − stock − piezas en camino`.

### Flujo de compra

1. Las **predicciones** (o el aviso de **stock bajo**) indican qué falta.
2. El gerente registra un **lote** (botón "Llenar con lo que sugiere el modelo"). Queda *Pendiente*: la predicción ya lo cuenta como "en camino".
3. Cuando llega la mercancía, lo marca como **recibido**: el stock sube y se actualiza el precio de compra.
4. Registra los **pagos al proveedor**; al pagar el total, el lote queda *Pagado* (cerrado) con el total pagado.

## Instalación

Requisitos: Python 3.10 o superior.

```bash
git clone https://github.com/AlejandroGuillermo7/plataforma-predictiva-gipsy.git
cd plataforma-predictiva-gipsy
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
python seed.py      # crea la base de datos con datos de ejemplo
python run.py       # abre http://127.0.0.1:5000
```

### Usuarios de prueba

| Usuario | Contraseña | Rol |
| --- | --- | --- |
| admin | admin123 | Administrador |
| gerente | gerente123 | Gerente |
| vendedor | vendedor123 | Vendedor |

> **Los datos que crea `seed.py` son de ejemplo**, no ventas reales de Gipsy. Para usar el historial real: `python seed.py --vacio` y después cargar el archivo en **Importar historial**. En `ejemplos/historial_ejemplo.csv` hay un archivo con el formato esperado (incluye filas con errores a propósito, para ver cómo se rechazan).

## Base de datos

Por defecto se usa **SQLite** (archivo `instance/gipsy.db`), que no requiere instalar nada.

### Con XAMPP (MySQL / MariaDB)

1. Abre el **XAMPP Control Panel** y da **Start** en **Apache** y **MySQL**.
2. Instala las dependencias (una sola vez): `pip install -r requirements.txt`
3. Doble clic en **`xampp_crear_bd.bat`**: crea la base `gipsy_db` y la llena con los datos de ejemplo.
4. Doble clic en **`xampp_iniciar.bat`** y abre http://127.0.0.1:5000
5. Para ver las tablas: http://localhost/phpmyadmin → base `gipsy_db`.

Los `.bat` usan el usuario `root` sin contraseña (como viene XAMPP). Si le pusiste contraseña, edítala en los dos archivos: `mysql+pymysql://root:TU_CONTRASEÑA@localhost:3306/gipsy_db?charset=utf8mb4`.

Desde la terminal (PowerShell) es lo mismo:

```powershell
$env:DATABASE_URL = "mysql+pymysql://root:@localhost:3306/gipsy_db?charset=utf8mb4"
python seed.py
python run.py
```

Para volver a SQLite en esa terminal: `Remove-Item Env:DATABASE_URL`.

**Importar el script en phpMyAdmin (sin Python):** pestaña **Importar** → archivo `sql/gipsy_db_mysql.sql` → **Importar**. Crea las 16 tablas, llaves, restricciones, vistas (`v_alerta_desabasto`, `v_stock_bajo`, `v_ganancia_prenda`, `v_saldo_lotes`, `v_baja_rotacion`) y los datos de ejemplo. Para regenerarlo: `python exportar_mysql.py`.

Si al iniciar aparece "No se pudo usar la base de datos", MySQL está apagado en XAMPP o falta correr `xampp_crear_bd.bat`.

## Pruebas

```bash
pytest
```

Incluye pruebas unitarias del modelo predictivo y pruebas de integración: inicio de sesión, permisos por rol, ventas, cancelaciones, importación, lotes (pendiente, recibido, pagado), pagos parciales y sobrepago, precios y ganancia, notificaciones obligatorias y reporte PDF.

## Estructura

```
app/
  __init__.py           configuración de Flask y base de datos
  models.py             tablas del modelo relacional
  auth.py               inicio de sesión y control por rol
  views.py              pantallas del sistema
  importador.py         importación y limpieza del historial
  modulo_predictivo.py  entrenamiento y pronóstico
  notificaciones.py     avisos de stock bajo, predicciones, lotes y pagos
  reportes.py           reporte de ventas y ganancias, PDF
  templates/            pantallas HTML
  static/estilos.css
seed.py                 datos de ejemplo
run.py                  arranque
exportar_mysql.py       genera sql/gipsy_db_mysql.sql para phpMyAdmin
xampp_crear_bd.bat      crea gipsy_db en XAMPP con datos de ejemplo
xampp_iniciar.bat       arranca la plataforma con la base de XAMPP
tests/                  pruebas con pytest
ejemplos/               archivo de ejemplo para importar
```

## Equipo 4

- Francisco Javier González Santiago (Product Owner, representante)
- Alejandro Guillermo Enríquez Rodríguez (Scrum Master)
- Luis Andrik Hernández Velasco
- Erick Yahir Gaytán Rodríguez
- Haniel Eliud Pérez Cruz
