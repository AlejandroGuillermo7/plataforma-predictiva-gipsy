"""
seed.py
-------
Crea la base de datos y la llena con DATOS DE EJEMPLO para demostrar la
plataforma. No son ventas reales de Gipsy: cuando se tenga el historial real,
se carga desde la pantalla "Importar historial".

Uso:
    python seed.py            # crea las tablas y los datos de ejemplo (borra lo anterior)
    python seed.py --vacio    # solo crea las tablas, catálogos y usuarios

Con XAMPP: definir DATABASE_URL (ver xampp_crear_bd.bat); la base gipsy_db
se crea sola si no existe.
"""

import random
import sys
from datetime import date, datetime, timedelta

from decimal import Decimal

from app import asegurar_base_mysql, create_app, db
from app.models import (Categoria, Color, Compra, DetalleCompra, DetalleVenta, Importacion,
                        PagoProveedor, Producto, Proveedor, Rol, Talla, Usuario, Variante, Venta)
from app.modulo_predictivo import generar_predicciones

USUARIOS = [  # nombre, usuario, contraseña, rol
    ("Administrador del sistema", "admin", "admin123", "Administrador"),
    ("Gerente de Gipsy", "gerente", "gerente123", "Gerente"),
    ("Vendedora 1", "vendedor", "vendedor123", "Vendedor"),
]

# modelo, descripción, categoría, temporada, colores, precio
PRODUCTOS = [
    ("B-12", "Blusa básica de algodón", "Blusa", "Todo el año", ["Blanco", "Negro"], 250),
    ("B-20", "Blusa de manga corta", "Blusa", "Primavera-Verano", ["Rosa", "Azul"], 230),
    ("F-05", "Falda midi", "Falda", "Primavera-Verano", ["Negro", "Azul"], 320),
    ("V-07", "Vestido casual", "Vestido", "Primavera-Verano", ["Negro", "Rojo"], 450),
    ("V-15", "Vestido de fiesta", "Vestido", "Todo el año", ["Negro", "Vino"], 690),
    ("P-03", "Pantalón de vestir", "Pantalón", "Todo el año", ["Beige", "Negro"], 380),
    ("S-08", "Suéter tejido", "Suéter", "Otoño-Invierno", ["Gris", "Vino"], 420),
]
# Proporción del precio que cuesta comprar cada modelo (para que la ganancia varíe)
COSTO = {"B-12": 0.48, "B-20": 0.55, "F-05": 0.52, "V-07": 0.58, "V-15": 0.45, "P-03": 0.60, "S-08": 0.50}
TALLAS = ["CH", "M", "G", "XG"]
PESO_TALLA = {"CH": 0.8, "M": 1.3, "G": 1.0, "XG": 0.4}


def factor_temporada(temporada: str, mes: int) -> float:
    """Multiplica la demanda según la temporada de la prenda."""
    if temporada == "Primavera-Verano":
        return 1.6 if mes in (3, 4, 5, 6, 7, 8) else 0.5
    if temporada == "Otoño-Invierno":
        return 1.8 if mes in (10, 11, 12, 1, 2) else 0.3
    return 1.2 if mes in (5, 12) else 1.0  # mayo (Día de las Madres) y diciembre


def crear_catalogos():
    roles = {n: Rol(nombre=n) for n in ("Administrador", "Gerente", "Vendedor")}
    db.session.add_all(roles.values())
    for nombre, usuario, contrasena, rol in USUARIOS:
        u = Usuario(nombre=nombre, usuario=usuario, rol=roles[rol])
        u.set_contrasena(contrasena)
        db.session.add(u)
    db.session.add_all([Talla(nombre=t) for t in TALLAS])
    db.session.add_all([Categoria(nombre=c) for c in ("Blusa", "Falda", "Vestido", "Pantalón", "Suéter", "Sin categoría")])
    db.session.add(Proveedor(nombre="Proveedor de ejemplo", telefono="5550000000", ciudad="Ciudad de México"))
    db.session.add(Proveedor(nombre="Textiles de ejemplo Oaxaca", telefono="9510000000", ciudad="Oaxaca"))
    db.session.commit()


def crear_productos(rng: random.Random):
    tallas = {t.nombre: t for t in Talla.query.all()}
    variantes = []
    for modelo, desc, cat, temporada, colores, precio in PRODUCTOS:
        categoria = Categoria.query.filter_by(nombre=cat).one()
        p = Producto(modelo=modelo, descripcion=desc, temporada=temporada, categoria=categoria)
        db.session.add(p)
        for nombre_color in colores:
            color = Color.query.filter_by(nombre=nombre_color).first() or Color(nombre=nombre_color)
            db.session.add(color)
            for t in TALLAS:
                v = Variante(producto=p, talla=tallas[t], color=color, precio_venta=precio,
                             costo=round(precio * COSTO[modelo], 2), stock=rng.randint(2, 14))
                db.session.add(v)
                variantes.append((v, temporada, PESO_TALLA[t]))
    db.session.commit()
    return variantes


def crear_ventas(variantes, rng: random.Random):
    """Simula ventas diarias desde enero de 2025 hasta hoy."""
    admin = Usuario.query.filter_by(usuario="admin").one()
    vendedor = Usuario.query.filter_by(usuario="vendedor").one()
    imp = Importacion(archivo="historial_ejemplo.xlsx", id_usuario=admin.id_usuario)
    db.session.add(imp)
    db.session.flush()

    # Una variante deja de venderse en junio de 2026 para mostrar la "baja rotación"
    rezagada = next(v for v, _, _ in variantes if v.producto.modelo == "P-03" and v.talla.nombre == "XG")
    inicio, fin = date(2025, 1, 1), date.today()
    corte_sistema = date(2026, 10, 1)  # a partir de aquí son ventas capturadas en el sistema
    dia, total_ventas, cargadas = inicio, 0, 0
    while dia <= fin:
        for v, temporada, peso in variantes:
            if v is rezagada and dia >= date(2026, 6, 1):
                continue
            tasa = 0.11 * peso * factor_temporada(temporada, dia.month)
            if rng.random() < tasa:
                cantidad = 1 if rng.random() < 0.8 else 2
                historica = dia < corte_sistema
                hora = datetime(dia.year, dia.month, dia.day, rng.randint(10, 19), rng.randint(0, 59))
                if hora > datetime.now():  # hoy: solo ventas que ya pudieron ocurrir
                    hora = datetime.now() - timedelta(minutes=rng.randint(5, 120))
                venta = Venta(fecha=hora, total=v.precio_venta * cantidad,
                              origen="Historico" if historica else "Sistema",
                              id_usuario=(admin if historica else vendedor).id_usuario,
                              id_importacion=imp.id_importacion if historica else None)
                venta.detalles.append(DetalleVenta(variante=v, cantidad=cantidad, precio_unitario=v.precio_venta,
                                                   costo_unitario=v.costo))
                db.session.add(venta)
                total_ventas += 1
                cargadas += historica
        dia += timedelta(days=1)
    imp.filas_cargadas = cargadas
    db.session.commit()
    return total_ventas


def crear_lotes(rng: random.Random, prioridad=()):
    """Tres lotes de ejemplo: uno pagado, uno recibido con abono y uno en camino."""
    gerente = Usuario.query.filter_by(usuario="gerente").one()
    prov1, prov2 = Proveedor.query.order_by(Proveedor.id_proveedor).all()[:2]
    variantes = Variante.query.order_by(Variante.id_variante).all()
    hoy = date.today()
    planes = [  # referencia, proveedor, días atrás del pedido, días para llegar, estado
        ("Paquete de temporada CDMX", prov1, 55, 4, "Pagado"),
        ("Lote reposición Oaxaca", prov2, 14, 3, "Recibido"),
        ("Paquete fin de año CDMX", prov1, 2, None, "Pendiente"),
    ]
    for referencia, prov, atras, llegada, estado in planes:
        lote = Compra(referencia=referencia, fecha=hoy - timedelta(days=atras), estado=estado,
                      id_proveedor=prov.id_proveedor, id_usuario=gerente.id_usuario, total=0,
                      fecha_recepcion=hoy - timedelta(days=atras - llegada) if llegada else None)
        elegidas = rng.sample(variantes, 6)
        if estado == "Pendiente" and prioridad:  # el lote en camino trae prendas que el modelo pidió
            ids = list(prioridad)[:3]
            elegidas = [v for v in variantes if v.id_variante in ids] + \
                       [v for v in elegidas if v.id_variante not in ids][:6 - len(ids)]
        for v in elegidas:
            lote.detalles.append(DetalleCompra(variante=v, cantidad=rng.randint(3, 8), costo_unitario=v.costo))
        lote.total = sum(d.costo_unitario * d.cantidad for d in lote.detalles)
        if estado == "Pagado":
            mitad = (lote.total / 2).quantize(Decimal("0.01"))
            lote.pagos += [PagoProveedor(fecha=lote.fecha_recepcion, monto=mitad, metodo="Transferencia",
                                         referencia="SPEI 001", id_usuario=gerente.id_usuario),
                           PagoProveedor(fecha=lote.fecha_recepcion + timedelta(days=15), monto=lote.total - mitad,
                                         metodo="Efectivo", referencia="Recibo 17", id_usuario=gerente.id_usuario)]
        elif estado == "Recibido":
            lote.pagos.append(PagoProveedor(fecha=lote.fecha_recepcion, monto=(lote.total * Decimal("0.4")).quantize(Decimal("0.01")),
                                            metodo="Efectivo", referencia="Anticipo", id_usuario=gerente.id_usuario))
        db.session.add(lote)
    db.session.commit()


def main():
    url = create_app().config["SQLALCHEMY_DATABASE_URI"]
    asegurar_base_mysql(url)
    app = create_app()
    print("Base de datos:", url.split("@")[-1] if "@" in url else url)
    with app.app_context():
        db.drop_all()
        db.create_all()
        crear_catalogos()
        print("Tablas, catálogos y usuarios creados.")
        if "--vacio" in sys.argv:
            return
        rng = random.Random(7)
        variantes = crear_productos(rng)
        n = crear_ventas(variantes, rng)
        print(f"{len(variantes)} variantes y {n} ventas de ejemplo creadas.")
        r = generar_predicciones(db.engine)
        print(f"Predicciones de {r['periodo']}: {r['algoritmo']} (MAE {r['mae']} piezas), "
              f"comparación: {r['errores']}")
        from app import notificaciones
        from app.views import notificar_predicciones, predicciones_actuales
        crear_lotes(rng, [f["variante"].id_variante for f in predicciones_actuales()[1] if f["sugerido"] > 0])
        notificar_predicciones()
        notificaciones.revisar_stock(Variante.query.all())
        db.session.commit()
        print("Lotes, pagos y notificaciones de ejemplo creados.")
        from app.vistas_sql import crear_vistas
        n = crear_vistas(db.engine)
        if n:
            print(f"{n} vistas creadas (v_saldo_lotes, v_stock_bajo, v_ganancia_prenda...).")
    print("Listo. Usuarios: admin/admin123, gerente/gerente123, vendedor/vendedor123")


if __name__ == "__main__":
    main()
