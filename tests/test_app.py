"""Pruebas de integración de la plataforma (login, roles, ventas e importación)."""
from pathlib import Path

from app import db
from datetime import date

from app.models import Compra, Importacion, Notificacion, Proveedor, Usuario, Variante, Venta
from tests.conftest import entrar

EJEMPLO = Path(__file__).resolve().parents[1] / "ejemplos" / "historial_ejemplo.csv"


def test_login_incorrecto(cliente):
    r = entrar(cliente, "admin", "mala")
    assert "incorrectos" in r.get_data(as_text=True)


def test_login_correcto_muestra_panel(cliente):
    r = entrar(cliente, "gerente", "gerente123")
    assert "Resumen de hoy" in r.get_data(as_text=True)


def test_vendedor_no_ve_predicciones(cliente):
    entrar(cliente, "vendedor", "vendedor123")
    assert cliente.get("/predicciones").status_code == 403


def test_venta_descuenta_stock(cliente, app):
    entrar(cliente, "vendedor", "vendedor123")
    v = Variante.query.first()
    antes = v.stock
    cliente.post("/ventas/nueva", data={"variante": [v.id_variante], "cantidad": ["1"]})
    db.session.refresh(v)
    assert v.stock == antes - 1
    assert Venta.query.count() == 1


def test_no_vende_sin_existencia(cliente):
    entrar(cliente, "vendedor", "vendedor123")
    v = Variante.query.first()
    r = cliente.post("/ventas/nueva", data={"variante": [v.id_variante], "cantidad": [str(v.stock + 1)]},
                     follow_redirects=True)
    assert "Sin existencia suficiente" in r.get_data(as_text=True)
    assert Venta.query.count() == 0


def test_gerente_cancela_y_regresa_stock(cliente):
    entrar(cliente, "gerente", "gerente123")
    v = Variante.query.first()
    antes = v.stock
    cliente.post("/ventas/nueva", data={"variante": [v.id_variante], "cantidad": ["2"]})
    venta = Venta.query.one()
    cliente.post(f"/ventas/{venta.id_venta}/cancelar")
    db.session.refresh(v)
    assert venta.estado == "Cancelada" and v.stock == antes


def test_importar_rechaza_filas_invalidas(cliente):
    entrar(cliente, "admin", "admin123")
    with open(EJEMPLO, "rb") as f:
        r = cliente.post("/importar", data={"archivo": (f, "historial_ejemplo.csv")},
                         content_type="multipart/form-data", follow_redirects=True)
    imp = Importacion.query.one()
    # 19 filas: 1 con cantidad 0, 2 con talla desconocida ("unitalla", "XXL") y 1 duplicada que se omite
    assert imp.filas_rechazadas == 3
    assert imp.filas_cargadas == 15
    assert "Importación terminada" in r.get_data(as_text=True)


# ----------------------------------------------------- lotes, pagos y avisos
def _crear_lote(cliente, v, cantidad=5, costo="100"):
    prov = Proveedor.query.first()
    cliente.post("/lotes", data={"proveedor": prov.id_proveedor, "referencia": "Lote prueba",
                                 "variante": [v.id_variante], "cantidad": [str(cantidad)],
                                 "costo": [costo]})
    return Compra.query.order_by(Compra.id_compra.desc()).first()


def test_lote_pendiente_no_suma_stock_pero_cuenta_en_camino(cliente):
    from app.views import piezas_en_camino
    entrar(cliente, "gerente", "gerente123")
    v = Variante.query.first()
    antes = v.stock
    lote = _crear_lote(cliente, v, 5)
    db.session.refresh(v)
    assert lote.estado == "Pendiente" and v.stock == antes
    assert piezas_en_camino()[v.id_variante] == 5


def test_recibir_lote_suma_stock_y_actualiza_costo(cliente):
    entrar(cliente, "gerente", "gerente123")
    v = Variante.query.first()
    antes = v.stock
    lote = _crear_lote(cliente, v, 5, "110")
    cliente.post(f"/lotes/{lote.id_compra}/recibir")
    db.session.refresh(v)
    assert lote.estado == "Recibido" and v.stock == antes + 5 and float(v.costo) == 110


def test_pago_parcial_y_cierre_del_lote(cliente):
    entrar(cliente, "gerente", "gerente123")
    v = Variante.query.first()
    lote = _crear_lote(cliente, v, 4, "100")  # total 400
    cliente.post(f"/lotes/{lote.id_compra}/recibir")
    cliente.post(f"/lotes/{lote.id_compra}/pagar", data={"monto": "150", "metodo": "Efectivo"})
    assert lote.estado == "Recibido" and float(lote.saldo) == 250
    cliente.post(f"/lotes/{lote.id_compra}/pagar", data={"monto": "300", "metodo": "Transferencia"})
    assert float(lote.saldo) == 250  # con transferencia no se acepta pagar de más
    cliente.post(f"/lotes/{lote.id_compra}/pagar", data={"monto": "250", "metodo": "Transferencia"})
    assert lote.estado == "Pagado" and float(lote.pagado) == 400


def test_pago_en_efectivo_con_cambio(cliente):
    entrar(cliente, "gerente", "gerente123")
    v = Variante.query.first()
    lote = _crear_lote(cliente, v, 4, "100")  # total 400
    cliente.post(f"/lotes/{lote.id_compra}/recibir")
    cliente.post(f"/lotes/{lote.id_compra}/pagar", data={"monto": "500", "metodo": "Efectivo"})
    pago = lote.pagos[0]
    assert lote.estado == "Pagado" and float(lote.pagado) == 400
    assert float(pago.recibido) == 500 and float(pago.cambio) == 100


def test_no_se_paga_lote_sin_recibir(cliente):
    entrar(cliente, "gerente", "gerente123")
    lote = _crear_lote(cliente, Variante.query.first())
    cliente.post(f"/lotes/{lote.id_compra}/pagar", data={"monto": "10", "metodo": "Efectivo"})
    assert lote.pagos == []


def test_vendedor_no_accede_a_lotes_ni_pagos(cliente):
    entrar(cliente, "vendedor", "vendedor123")
    assert cliente.get("/lotes").status_code == 403
    assert cliente.get("/pagos").status_code == 403


def test_alta_de_producto_nace_sin_stock(cliente):
    entrar(cliente, "admin", "admin123")
    cliente.post("/inventario/nuevo", data={"modelo": "B-99", "categoria": 1, "talla": 1, "color": "Verde",
                                            "precio": "300", "costo": "150", "stock_minimo": "2"})
    v = Variante.query.join(Variante.producto).filter_by(modelo="B-99").one()
    assert v.stock == 0 and v.stock_minimo == 2


def test_precio_venta_debe_superar_costo(cliente):
    entrar(cliente, "gerente", "gerente123")
    v = Variante.query.first()
    cliente.post(f"/precios/{v.id_variante}", data={"costo": "500", "precio": "400", "stock_minimo": "3"})
    db.session.refresh(v)
    assert float(v.precio_venta) != 400
    cliente.post(f"/precios/{v.id_variante}", data={"costo": "120", "precio": "300", "stock_minimo": "3"})
    db.session.refresh(v)
    assert float(v.ganancia) == 180


def test_stock_bajo_genera_notificacion_obligatoria(cliente):
    v = Variante.query.first()
    v.stock, v.stock_minimo = 4, 3
    db.session.commit()
    entrar(cliente, "vendedor", "vendedor123")
    cliente.post("/ventas/nueva", data={"variante": [v.id_variante], "cantidad": ["2"]})
    gerente = Usuario.query.filter_by(usuario="gerente").one()
    assert Notificacion.query.filter_by(id_usuario=gerente.id_usuario, tipo="Stock bajo").count() == 1
    cliente.get("/logout")
    entrar(cliente, "gerente", "gerente123")
    r = cliente.get("/inventario")
    assert r.status_code == 302 and "/notificaciones" in r.headers["Location"]
    cliente.post("/notificaciones/leidas", data={"siguiente": "/inventario"})
    assert cliente.get("/inventario").status_code == 200


def test_venta_guarda_costo_y_ganancia(cliente):
    entrar(cliente, "vendedor", "vendedor123")
    v = Variante.query.first()
    cliente.post("/ventas/nueva", data={"variante": [v.id_variante], "cantidad": ["1"]})
    venta = Venta.query.one()
    assert venta.ganancia == v.precio_venta - v.costo


def test_reporte_con_ganancia_y_pdf(cliente):
    entrar(cliente, "vendedor", "vendedor123")
    v = Variante.query.first()
    cliente.post("/ventas/nueva", data={"variante": [v.id_variante], "cantidad": ["1"]})
    cliente.get("/logout")
    entrar(cliente, "gerente", "gerente123")
    cliente.post("/notificaciones/leidas")  # por si la venta generó un aviso de stock bajo
    hoy = date.today().isoformat()
    html = cliente.get(f"/reportes?desde={hoy}&hasta={hoy}", follow_redirects=True).get_data(as_text=True)
    assert "Ganancia bruta" in html
    pdf = cliente.get(f"/reportes/pdf?desde={hoy}&hasta={hoy}")
    assert pdf.mimetype == "application/pdf" and pdf.data[:4] == b"%PDF"


def test_aviso_de_stock_lleva_a_cada_rol_a_su_pantalla(cliente):
    from app import notificaciones as avisos
    v = Variante.query.first()
    v.stock, v.stock_minimo = 1, 3
    avisos.revisar_stock([v])
    db.session.commit()
    admin = Usuario.query.filter_by(usuario="admin").one()
    gerente = Usuario.query.filter_by(usuario="gerente").one()
    assert Notificacion.query.filter_by(id_usuario=admin.id_usuario).one().enlace == "/inventario"
    assert Notificacion.query.filter_by(id_usuario=gerente.id_usuario).one().enlace.startswith("/lotes")
    entrar(cliente, "admin", "admin123")
    r = cliente.post("/notificaciones/leidas", data={"siguiente": "/inventario"})
    assert r.headers["Location"].endswith("/inventario")
    assert cliente.get("/inventario").status_code == 200
    assert "no es para tu rol" in cliente.get("/lotes").get_data(as_text=True)
