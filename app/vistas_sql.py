"""Vistas de consulta para MySQL/MariaDB. Las crea seed.py y las incluye exportar_mysql.py."""

VISTAS = """
-- ------------------------- VISTAS -------------------------
-- Prendas con riesgo de desabasto: venta estimada contra stock + lo que viene en camino
CREATE OR REPLACE VIEW v_alerta_desabasto AS
SELECT v.id_variante, p.modelo, t.nombre AS talla, c.nombre AS color, v.stock,
       COALESCE(cam.en_camino, 0) AS en_camino, pr.cantidad_estimada,
       pr.cantidad_estimada - v.stock - COALESCE(cam.en_camino, 0) AS sugerido_comprar
FROM variante v
JOIN producto p    ON p.id_producto = v.id_producto
JOIN talla t       ON t.id_talla = v.id_talla
JOIN color c       ON c.id_color = v.id_color
JOIN prediccion pr ON pr.id_variante = v.id_variante
LEFT JOIN (SELECT dc.id_variante, SUM(dc.cantidad) AS en_camino
           FROM detalle_compra dc JOIN compra co ON co.id_compra = dc.id_compra
           WHERE co.estado = 'Pendiente' GROUP BY dc.id_variante) cam ON cam.id_variante = v.id_variante
WHERE pr.periodo_inicio = (SELECT MAX(periodo_inicio) FROM prediccion)
  AND v.stock + COALESCE(cam.en_camino, 0) < pr.cantidad_estimada;

-- Prendas en o debajo de su stock mínimo
CREATE OR REPLACE VIEW v_stock_bajo AS
SELECT v.id_variante, p.modelo, t.nombre AS talla, c.nombre AS color, v.stock, v.stock_minimo
FROM variante v
JOIN producto p ON p.id_producto = v.id_producto
JOIN talla t    ON t.id_talla = v.id_talla
JOIN color c    ON c.id_color = v.id_color
WHERE v.stock <= v.stock_minimo;

-- Precio de compra, de venta y ganancia por prenda
CREATE OR REPLACE VIEW v_ganancia_prenda AS
SELECT v.id_variante, p.modelo, t.nombre AS talla, c.nombre AS color,
       v.costo AS precio_compra, v.precio_venta, v.precio_venta - v.costo AS ganancia,
       ROUND((v.precio_venta - v.costo) / v.precio_venta * 100, 1) AS margen_pct
FROM variante v
JOIN producto p ON p.id_producto = v.id_producto
JOIN talla t    ON t.id_talla = v.id_talla
JOIN color c    ON c.id_color = v.id_color;

-- Saldo de cada lote con su proveedor
CREATE OR REPLACE VIEW v_saldo_lotes AS
SELECT co.id_compra, co.referencia, pv.nombre AS proveedor, co.estado, co.total,
       COALESCE(SUM(pg.monto), 0) AS pagado, co.total - COALESCE(SUM(pg.monto), 0) AS saldo
FROM compra co
JOIN proveedor pv ON pv.id_proveedor = co.id_proveedor
LEFT JOIN pago_proveedor pg ON pg.id_compra = co.id_compra
WHERE co.estado <> 'Cancelado'
GROUP BY co.id_compra, co.referencia, pv.nombre, co.estado, co.total;

-- Prendas con existencias sin ventas en los últimos 60 días
CREATE OR REPLACE VIEW v_baja_rotacion AS
SELECT v.id_variante, p.modelo, t.nombre AS talla, c.nombre AS color,
       v.stock, MAX(ve.fecha) AS ultima_venta
FROM variante v
JOIN producto p ON p.id_producto = v.id_producto
JOIN talla t    ON t.id_talla = v.id_talla
JOIN color c    ON c.id_color = v.id_color
LEFT JOIN detalle_venta dv ON dv.id_variante = v.id_variante
LEFT JOIN venta ve ON ve.id_venta = dv.id_venta AND ve.estado = 'Activa'
WHERE v.stock > 0
GROUP BY v.id_variante, p.modelo, t.nombre, c.nombre, v.stock
HAVING ultima_venta IS NULL OR ultima_venta < NOW() - INTERVAL 60 DAY;

-- Consultas de ejemplo:
-- SELECT * FROM v_alerta_desabasto;
-- SELECT * FROM v_stock_bajo;
-- SELECT * FROM v_ganancia_prenda ORDER BY margen_pct;
-- SELECT * FROM v_saldo_lotes WHERE saldo > 0;
"""


def crear_vistas(engine) -> int:
    """Crea (o reemplaza) las vistas si la base es MySQL/MariaDB. Devuelve cuántas creó."""
    if not engine.dialect.name.startswith("mysql"):
        return 0
    from sqlalchemy import text
    sentencias = [b.strip() for b in VISTAS.split(";") if "CREATE" in b]
    with engine.begin() as con:
        for sentencia in sentencias:
            sql = sentencia[sentencia.index("CREATE"):]
            con.execute(text(sql))
    return len(sentencias)
