"""
Reportes de ventas, ganancias y predicciones (HU10, RF13).

resumen_ventas() calcula los indicadores de un periodo, incluido el desglose
de ganancia (ingresos - costo de lo vendido), y generar_pdf() los convierte
en un documento PDF que el gerente puede descargar.
"""

from datetime import date, datetime, time
from decimal import Decimal
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func

from . import db
from .models import Categoria, Compra, DetalleVenta, PagoProveedor, Producto, Variante, Venta


def _margen(ganancia, ingresos) -> float:
    return float(ganancia) / float(ingresos) * 100 if ingresos else 0.0


def resumen_ventas(desde: date, hasta: date) -> dict:
    """Indicadores de las ventas activas entre dos fechas (ambas incluidas)."""
    inicio, fin = datetime.combine(desde, time.min), datetime.combine(hasta, time.max)
    filtro = [Venta.estado == "Activa", Venta.fecha >= inicio, Venta.fecha <= fin]
    costo_pieza = func.coalesce(DetalleVenta.costo_unitario, Variante.costo)
    importe = func.sum(DetalleVenta.cantidad * DetalleVenta.precio_unitario)
    costo = func.sum(DetalleVenta.cantidad * costo_pieza)

    tickets = db.session.query(func.count(Venta.id_venta)).filter(*filtro).scalar()
    base = (db.session.query(DetalleVenta)
            .join(Venta, Venta.id_venta == DetalleVenta.id_venta)
            .join(Variante, Variante.id_variante == DetalleVenta.id_variante)
            .filter(*filtro))
    piezas, ingresos, costo_total = base.with_entities(
        func.coalesce(func.sum(DetalleVenta.cantidad), 0),
        func.coalesce(importe, 0), func.coalesce(costo, 0)).one()
    ingresos, costo_total = Decimal(ingresos), Decimal(costo_total)

    por_categoria = []
    for nombre, pz, ing, cos in (base.join(Producto).join(Categoria, Producto.id_categoria == Categoria.id_categoria)
                                 .with_entities(Categoria.nombre, func.sum(DetalleVenta.cantidad), importe, costo)
                                 .group_by(Categoria.nombre).order_by(importe.desc()).all()):
        ing, cos = Decimal(ing), Decimal(cos)
        por_categoria.append({"nombre": nombre, "piezas": int(pz), "ingresos": ing, "costo": cos,
                              "ganancia": ing - cos, "margen": _margen(ing - cos, ing)})

    top = []
    for id_var, pz, ing, cos in (base.with_entities(DetalleVenta.id_variante, func.sum(DetalleVenta.cantidad),
                                                    importe, costo)
                                 .group_by(DetalleVenta.id_variante)
                                 .order_by(func.sum(DetalleVenta.cantidad).desc()).limit(10).all()):
        ing, cos = Decimal(ing), Decimal(cos)
        top.append({"variante": db.session.get(Variante, id_var), "piezas": int(pz),
                    "ingresos": ing, "ganancia": ing - cos})

    recibidos = Compra.query.filter(Compra.fecha_recepcion >= desde, Compra.fecha_recepcion <= hasta,
                                    Compra.estado.in_(("Recibido", "Pagado"))).all()
    pagado = (db.session.query(func.coalesce(func.sum(PagoProveedor.monto), 0))
              .filter(PagoProveedor.fecha >= desde, PagoProveedor.fecha <= hasta).scalar())

    return {"desde": desde, "hasta": hasta, "tickets": tickets, "piezas": int(piezas),
            "total": ingresos, "costo": costo_total, "ganancia": ingresos - costo_total,
            "margen": _margen(ingresos - costo_total, ingresos),
            "por_categoria": por_categoria, "top": top,
            "lotes_recibidos": len(recibidos),
            "comprado": sum((c.total for c in recibidos), Decimal(0)),
            "pagado_proveedores": Decimal(pagado)}


def _tabla(filas, anchos):
    t = Table(filas, colWidths=anchos, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f9e7ee")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#8d2e4d")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e7dfd8")),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return t


def _d(valor) -> str:
    return f"${float(valor):,.2f}"


def generar_pdf(resumen: dict, periodo_pred, predicciones: list) -> bytes:
    """Crea el PDF con ventas, ganancias, pagos y recomendaciones de compra."""
    salida = BytesIO()
    doc = SimpleDocTemplate(salida, pagesize=letter, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                            title="Reporte de ventas y predicciones - Gipsy")
    estilos = getSampleStyleSheet()
    r = resumen
    contenido = [
        Paragraph("Gipsy · Reporte de ventas, ganancias y predicciones", estilos["Title"]),
        Paragraph(f"Periodo: {r['desde']:%d/%m/%Y} al {r['hasta']:%d/%m/%Y} · "
                  f"Generado el {datetime.now():%d/%m/%Y %H:%M}", estilos["Normal"]),
        Spacer(1, 12),
        _tabla([["Indicador", "Valor"],
                ["Ventas (ingresos)", _d(r["total"])],
                ["Costo de lo vendido", _d(r["costo"])],
                ["Ganancia bruta", _d(r["ganancia"])],
                ["Margen", f"{r['margen']:.1f} %"],
                ["Tickets", f"{r['tickets']:,}"],
                ["Piezas vendidas", f"{r['piezas']:,}"],
                ["Lotes recibidos (importe)", f"{r['lotes_recibidos']} ({_d(r['comprado'])})"],
                ["Pagado a proveedores", _d(r["pagado_proveedores"])]], [9 * cm, 6 * cm]),
        Spacer(1, 14),
        Paragraph("Desglose de ganancia por categoría", estilos["Heading2"]),
        _tabla([["Categoría", "Piezas", "Ingresos", "Costo", "Ganancia", "Margen"]] +
               [[c["nombre"], f"{c['piezas']:,}", _d(c["ingresos"]), _d(c["costo"]),
                 _d(c["ganancia"]), f"{c['margen']:.0f} %"] for c in r["por_categoria"]],
               [3.6 * cm, 1.8 * cm, 2.9 * cm, 2.9 * cm, 2.9 * cm, 1.9 * cm]),
        Spacer(1, 14),
        Paragraph("Prendas más vendidas", estilos["Heading2"]),
        _tabla([["Prenda", "Piezas", "Ingresos", "Ganancia"]] +
               [[t["variante"].etiqueta, f"{t['piezas']:,}", _d(t["ingresos"]), _d(t["ganancia"])]
                for t in r["top"]], [7.5 * cm, 2.2 * cm, 3.3 * cm, 3.3 * cm]),
    ]
    if predicciones:
        sugeridas = [[f["variante"].etiqueta, f["stock"], f["en_camino"], f["estimado"], f["sugerido"]]
                     for f in predicciones if f["sugerido"] > 0] or [["Sin compras sugeridas", "", "", "", ""]]
        contenido += [
            Spacer(1, 14),
            Paragraph(f"Recomendaciones de compra · {periodo_pred:%m/%Y}", estilos["Heading2"]),
            Paragraph(f"Modelo: {predicciones[0]['pred'].algoritmo} · MAE: {predicciones[0]['pred'].mae} "
                      "piezas · Sugerido = venta estimada − stock − en camino", estilos["Normal"]),
            Spacer(1, 6),
            _tabla([["Prenda", "Stock", "En camino", "Estimada", "Sugerido"]] + sugeridas,
                   [7 * cm, 2 * cm, 2.4 * cm, 2.4 * cm, 2.4 * cm]),
        ]
    doc.build(contenido)
    return salida.getvalue()
