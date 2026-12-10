"""
Vistas de la plataforma: panel, inventario, ventas, usuarios, importación
del historial, predicciones, lotes de compra, pagos a proveedores, precios y
ganancias, notificaciones y reportes.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func

from . import db, importador, modulo_predictivo
from . import notificaciones as avisos
from . import reportes as reportes_mod
from .auth import requiere_rol
from .models import (Categoria, Color, Compra, DetalleCompra, DetalleVenta, Importacion,
                     Notificacion, PagoProveedor, Prediccion, Producto, Proveedor, Rol, Talla, Usuario,
                     Variante, Venta)

bp = Blueprint("views", __name__)

DIAS_BAJA_ROTACION = 60
POR_PAGINA_INVENTARIO = 15


# ----------------------------------------------------- notificaciones forzosas
LIBRES = {"views.notificaciones", "views.marcar_notificaciones", "auth.logout", "auth.login", "static"}


@bp.before_app_request
def forzar_notificaciones():
    """Si el usuario tiene avisos sin leer, debe verlos antes de usar cualquier otra pantalla."""
    if (request.method == "GET" and current_user.is_authenticated
            and request.endpoint not in LIBRES and avisos.contar_pendientes(current_user)):
        return redirect(url_for("views.notificaciones", siguiente=request.full_path.rstrip("?")))


@bp.app_errorhandler(403)
def sin_permiso(_error):
    """Pantalla amable cuando un rol entra a una sección que no le corresponde."""
    if current_user.is_authenticated:
        return render_template("sin_permiso.html"), 403
    return "Sin permiso", 403


@bp.app_context_processor
def datos_menu():
    if current_user.is_authenticated:
        return {"avisos_sin_leer": avisos.contar_pendientes(current_user)}
    return {}


# ----------------------------------------------------------------- consultas
def piezas_en_camino() -> dict:
    """Piezas pedidas en lotes pendientes de recibir, por variante."""
    return dict(db.session.query(DetalleCompra.id_variante, func.sum(DetalleCompra.cantidad))
                .join(Compra).filter(Compra.estado == "Pendiente")
                .group_by(DetalleCompra.id_variante).all())


def predicciones_actuales():
    """Predicciones del periodo más reciente.

    La cantidad sugerida ya descuenta el stock de la tienda y lo que viene en
    lotes pendientes: sugerido = venta estimada - stock - en camino.
    """
    ultimo = db.session.query(func.max(Prediccion.periodo_inicio)).scalar()
    if ultimo is None:
        return None, []
    camino = piezas_en_camino()
    filas = []
    for p in Prediccion.query.filter_by(periodo_inicio=ultimo).all():
        v = p.variante
        en_camino = int(camino.get(v.id_variante, 0))
        filas.append({
            "variante": v,
            "stock": v.stock,
            "en_camino": en_camino,
            "estimado": p.cantidad_estimada,
            "sugerido": max(p.cantidad_estimada - v.stock - en_camino, 0),
            "alerta": v.stock + en_camino < p.cantidad_estimada,
            "pred": p,
        })
    filas.sort(key=lambda f: (-f["sugerido"], -f["estimado"]))
    return ultimo, filas


def baja_rotacion(dias: int = DIAS_BAJA_ROTACION):
    """Variantes con existencias que no se han vendido en los últimos `dias` días (HU08)."""
    ultimas = dict(
        db.session.query(DetalleVenta.id_variante, func.max(Venta.fecha))
        .join(Venta, Venta.id_venta == DetalleVenta.id_venta)
        .filter(Venta.estado == "Activa")
        .group_by(DetalleVenta.id_variante)
        .all()
    )
    limite = datetime.now() - timedelta(days=dias)
    resultado = []
    for v in Variante.query.filter(Variante.stock > 0).all():
        ultima = ultimas.get(v.id_variante)
        if isinstance(ultima, str):  # SQLite puede devolver texto
            ultima = datetime.fromisoformat(ultima)
        if ultima is None or ultima < limite:
            resultado.append({"variante": v, "ultima": ultima})
    resultado.sort(key=lambda r: r["ultima"] or datetime.min)
    return resultado


# --------------------------------------------------------------------- panel
@bp.route("/")
@login_required
def panel():
    """Pantalla 2: resumen del día."""
    hoy = date.today()
    inicio = datetime.combine(hoy, datetime.min.time())
    ventas_hoy = (db.session.query(func.coalesce(func.sum(Venta.total), 0))
                  .filter(Venta.fecha >= inicio, Venta.estado == "Activa").scalar())
    periodo, preds = predicciones_actuales()
    alertas = [f for f in preds if f["alerta"]]
    rezagadas = baja_rotacion()
    stock_bajo = (Variante.query.filter(Variante.stock <= Variante.stock_minimo)
                  .order_by(Variante.stock).all())
    return render_template("panel.html", ventas_hoy=ventas_hoy, alertas=alertas,
                           rezagadas=rezagadas, periodo=periodo, stock_bajo=stock_bajo)


# ---------------------------------------------------------------- inventario
@bp.route("/inventario")
@login_required
def inventario():
    """Pantalla 4: consulta de existencias con filtros y paginación (HU04)."""
    q = (Variante.query.join(Producto).join(Talla).join(Color)
         .join(Categoria, Producto.id_categoria == Categoria.id_categoria))
    filtros = {k: request.args.get(k, "") for k in ("modelo", "categoria", "talla", "color")}
    if filtros["modelo"]:
        q = q.filter(Producto.modelo.ilike(f"%{filtros['modelo']}%"))
    if filtros["categoria"]:
        q = q.filter(Categoria.id_categoria == int(filtros["categoria"]))
    if filtros["talla"]:
        q = q.filter(Talla.id_talla == int(filtros["talla"]))
    if filtros["color"]:
        q = q.filter(Color.id_color == int(filtros["color"]))

    todas_filtradas = q.all()
    totales = {
        "variantes": len(todas_filtradas),
        "sin_stock": sum(1 for v in todas_filtradas if v.stock == 0),
        "stock_total": sum((v.stock for v in todas_filtradas), 0),
    }

    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", POR_PAGINA_INVENTARIO, type=int)
    if por_pagina not in (10, 25, 50, 100):
        por_pagina = POR_PAGINA_INVENTARIO
    paginacion = q.order_by(Producto.modelo, Talla.id_talla, Color.nombre).paginate(
        page=pagina, per_page=por_pagina, error_out=False
    )
    filtros_activos = {k: v for k, v in filtros.items() if v}

    return render_template(
        "inventario_fixed.html",
        variantes=paginacion.items,
        paginacion=paginacion,
        filtros=filtros,
        filtros_activos=filtros_activos,
        totales=totales,
        categorias=Categoria.query.order_by(Categoria.nombre).all(),
        tallas=Talla.query.order_by(Talla.id_talla).all(),
        colores=Color.query.order_by(Color.nombre).all(),
    )


@bp.route("/inventario/nuevo", methods=["POST"])
@requiere_rol("Administrador")
def nuevo_producto():
    """Alta de producto y variante (HU02).

    La prenda nace con stock 0: la mercancía solo entra al inventario al recibir
    un lote de compra (control de pedidos obligatorio).
    """
    f = request.form
    try:
        modelo = f["modelo"].strip().upper()
        precio, costo = Decimal(f["precio"]), Decimal(f["costo"])
        minimo = int(f.get("stock_minimo") or 3)
        if not modelo or precio <= 0 or costo < 0 or minimo < 0:
            raise ValueError
    except (KeyError, ValueError, ArithmeticError):
        flash("Revisa los datos del producto: modelo, precio y costo son obligatorios.", "error")
        return redirect(url_for("views.inventario"))
    if precio <= costo:
        flash("El precio de venta debe ser mayor al costo de compra.", "error")
        return redirect(url_for("views.inventario"))

    producto = Producto.query.filter_by(modelo=modelo).first()
    if producto is None:
        producto = Producto(modelo=modelo, descripcion=f.get("descripcion", "").strip(),
                            temporada=f.get("temporada", "Todo el año"),
                            id_categoria=int(f["categoria"]))
        db.session.add(producto)
        db.session.flush()
    color_nombre = f["color"].strip().capitalize()
    color = Color.query.filter_by(nombre=color_nombre).first() or Color(nombre=color_nombre)
    db.session.add(color)
    db.session.flush()
    variante = Variante.query.filter_by(id_producto=producto.id_producto, id_talla=int(f["talla"]),
                                        id_color=color.id_color).first()
    if variante:
        db.session.rollback()
        flash(f"La variante {variante.etiqueta} ya existe. Para surtirla registra un lote.", "error")
        return redirect(url_for("views.inventario"))
    variante = Variante(id_producto=producto.id_producto, id_talla=int(f["talla"]),
                        id_color=color.id_color, precio_venta=precio, costo=costo, stock=0,
                        stock_minimo=minimo)
    db.session.add(variante)
    db.session.commit()
    flash(f"Producto {modelo} registrado con stock 0. El gerente lo surte desde Lotes.", "ok")
    return redirect(url_for("views.inventario"))


@bp.route("/inventario/<int:id_variante>/modificar", methods=["POST"])
@requiere_rol("Administrador")
def modificar_variante_inventario(id_variante):
    v = db.get_or_404(Variante, id_variante)
    try:
        precio = Decimal(request.form["precio"])
        costo = Decimal(request.form["costo"])
        minimo = int(request.form["stock_minimo"])
        stock = int(request.form.get("stock", v.stock))
        if precio <= costo or costo <= 0 or minimo < 0 or stock < 0:
            raise ValueError
        v.precio_venta, v.costo, v.stock_minimo, v.stock = precio, costo, minimo, stock
        db.session.commit()
        flash(f"{v.etiqueta} actualizado.", "ok")
    except (KeyError, ValueError, ArithmeticError):
        db.session.rollback()
        flash("Revisa precio, costo, stock mínimo y stock.", "error")
    return redirect(url_for("views.inventario", pagina=request.args.get("pagina"),
                        por_pagina=request.args.get("por_pagina")))


@bp.route("/inventario/lote/modificar", methods=["POST"])
@requiere_rol("Administrador")
def modificar_lote_inventario():
    ids = [int(x) for x in request.form.getlist("ids") if x.isdigit()]
    if not ids:
        flash("Selecciona al menos una variante.", "error")
        return redirect(url_for("views.inventario"))
    try:
        precio = Decimal(request.form["precio"]) if request.form.get("precio") else None
        costo = Decimal(request.form["costo"]) if request.form.get("costo") else None
        minimo = int(request.form["stock_minimo"]) if request.form.get("stock_minimo") else None
        ajuste = int(request.form["ajuste_stock"] or 0)
        modo = request.form.get("modo_stock", "establecer")
        if precio is not None and precio <= 0:
            raise ValueError
        if costo is not None and costo <= 0:
            raise ValueError
        if minimo is not None and minimo < 0:
            raise ValueError
        for id_variante in ids:
            v = db.session.get(Variante, id_variante)
            if not v:
                continue
            if precio is not None:
                v.precio_venta = precio
            if costo is not None:
                v.costo = costo
            if minimo is not None:
                v.stock_minimo = minimo
            if ajuste:
                v.stock = max(0, v.stock + ajuste) if modo == "sumar" else max(0, ajuste)
            if v.precio_venta <= v.costo:
                raise ValueError
        db.session.commit()
        flash(f"Se modificaron {len(ids)} variantes en lote.", "ok")
    except (ValueError, ArithmeticError):
        db.session.rollback()
        flash("Revisa los valores; el precio de venta debe ser mayor al costo.", "error")
    return redirect(url_for("views.inventario"))


# ------------------------------------------------------------------ ventas
@bp.route("/ventas")
@requiere_rol("Vendedor", "Gerente")
def ventas():
    """Pantalla 5: registro de ventas y últimas ventas del sistema."""
    variantes = (Variante.query.join(Producto).filter(Variante.stock > 0)
                 .order_by(Producto.modelo).all())
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100): por_pagina = 15
    paginacion = (Venta.query.filter_by(origen="Sistema")
                  .order_by(Venta.fecha.desc()).paginate(page=pagina, per_page=por_pagina, error_out=False))
    return render_template("ventas.html", variantes=variantes, recientes=paginacion.items,
                           paginacion=paginacion, por_pagina=por_pagina)


@bp.route("/ventas/nueva", methods=["POST"])
@requiere_rol("Vendedor", "Gerente")
def nueva_venta():
    """Registra una venta y descuenta el inventario (HU03). No vende sin existencia."""
    piezas = {}
    for id_var, cant in zip(request.form.getlist("variante"), request.form.getlist("cantidad")):
        if id_var and cant and int(cant) > 0:
            piezas[int(id_var)] = piezas.get(int(id_var), 0) + int(cant)
    if not piezas:
        flash("Agrega al menos una prenda con cantidad.", "error")
        return redirect(url_for("views.ventas"))

    venta = Venta(id_usuario=current_user.id_usuario, origen="Sistema")
    total = Decimal(0)
    for id_var, cant in piezas.items():
        v = db.session.get(Variante, id_var)
        if v is None or v.stock < cant:
            db.session.rollback()
            flash(f"Sin existencia suficiente de {v.etiqueta if v else 'la prenda'}.", "error")
            return redirect(url_for("views.ventas"))
        v.stock -= cant
        venta.detalles.append(DetalleVenta(id_variante=id_var, cantidad=cant,
                                           precio_unitario=v.precio_venta, costo_unitario=v.costo))
        total += v.precio_venta * cant
    venta.total = total
    db.session.add(venta)
    avisos.revisar_stock(db.session.get(Variante, i) for i in piezas)
    db.session.commit()
    flash(f"Venta registrada por ${total:,.2f}.", "ok")
    return redirect(url_for("views.ventas"))


@bp.route("/ventas/<int:id_venta>/cancelar", methods=["POST"])
@requiere_rol("Gerente")
def cancelar_venta(id_venta):
    """Solo el gerente cancela; el stock se regresa (HU05)."""
    venta = db.get_or_404(Venta, id_venta)
    if venta.estado == "Activa":
        for d in venta.detalles:
            d.variante.stock += d.cantidad
        venta.estado = "Cancelada"
        db.session.commit()
        flash(f"Venta {id_venta} cancelada y stock devuelto.", "ok")
    return redirect(url_for("views.ventas"))


# ------------------------------------------------------------------ usuarios
@bp.route("/usuarios", methods=["GET", "POST"])
@requiere_rol("Administrador")
def usuarios():
    """Pantalla 6: administración de usuarios (HU09)."""
    if request.method == "POST":
        f = request.form
        if not (f.get("nombre") and f.get("usuario") and len(f.get("contrasena", "")) >= 6):
            flash("Nombre, usuario y una contraseña de al menos 6 caracteres son obligatorios.", "error")
        elif Usuario.query.filter_by(usuario=f["usuario"].strip()).first():
            flash("Ese nombre de usuario ya existe.", "error")
        else:
            u = Usuario(nombre=f["nombre"].strip(), usuario=f["usuario"].strip(), id_rol=int(f["rol"]))
            u.set_contrasena(f["contrasena"])
            db.session.add(u)
            db.session.commit()
            flash(f"Usuario {u.usuario} creado.", "ok")
        return redirect(url_for("views.usuarios"))
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100): por_pagina = 15
    paginacion = Usuario.query.order_by(Usuario.nombre).paginate(page=pagina, per_page=por_pagina,
                                                                  error_out=False)
    return render_template("usuarios.html", usuarios=paginacion.items,
                           paginacion=paginacion, por_pagina=por_pagina,
                           roles=Rol.query.all())


@bp.route("/usuarios/<int:id_usuario>/estado", methods=["POST"])
@requiere_rol("Administrador")
def cambiar_estado(id_usuario):
    """Activa o desactiva un usuario (baja lógica)."""
    u = db.get_or_404(Usuario, id_usuario)
    if u.id_usuario == current_user.id_usuario:
        flash("No puedes desactivar tu propio usuario.", "error")
    else:
        u.activo = not u.activo
        db.session.commit()
    return redirect(url_for("views.usuarios"))


@bp.route("/usuarios/<int:id_usuario>/editar", methods=["POST"])
@requiere_rol("Administrador")
def editar_usuario(id_usuario):
    u = db.get_or_404(Usuario, id_usuario)
    f = request.form
    nombre = f.get("nombre", "").strip()
    usuario = f.get("usuario", "").strip()
    contrasena = f.get("contrasena", "")
    try:
        id_rol = int(f["rol"])
    except (KeyError, ValueError):
        flash("Selecciona un rol válido.", "error")
        return redirect(url_for("views.usuarios"))
    existente = Usuario.query.filter(Usuario.usuario == usuario, Usuario.id_usuario != u.id_usuario).first()
    if not nombre or not usuario:
        flash("Nombre y usuario son obligatorios.", "error")
    elif existente:
        flash("Ese nombre de usuario ya está en uso.", "error")
    elif contrasena and len(contrasena) < 6:
        flash("La nueva contraseña debe tener al menos 6 caracteres.", "error")
    else:
        u.nombre, u.usuario, u.id_rol = nombre, usuario, id_rol
        if contrasena:
            u.set_contrasena(contrasena)
        db.session.commit()
        flash(f"Usuario {u.usuario} actualizado.", "ok")
    return redirect(url_for("views.usuarios"))


# ------------------------------------------------------------------ importar
@bp.route("/importar", methods=["GET", "POST"])
@requiere_rol("Administrador")
def importar():
    """Pantalla 7: importar historial de ventas desde Excel o CSV (HU11, HU12)."""
    resumen = None
    if request.method == "POST":
        archivo = request.files.get("archivo")
        if not archivo or not archivo.filename:
            flash("Selecciona un archivo .xlsx o .csv.", "error")
        else:
            try:
                df = importador.leer_archivo(archivo, archivo.filename)
                validos, rechazados = importador.limpiar(df)
                imp = importador.guardar(validos, rechazados, archivo.filename, current_user.id_usuario)
                motivos = rechazados["motivo"].value_counts().to_dict() if len(rechazados) else {}
                resumen = {"imp": imp, "motivos": motivos}
            except Exception as error:  # archivo dañado o sin columnas
                db.session.rollback()
                flash(f"No se pudo importar el archivo: {error}", "error")
    historial = Importacion.query.order_by(Importacion.fecha.desc()).limit(10).all()
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100): por_pagina = 15
    paginacion = Importacion.query.order_by(Importacion.fecha.desc()).paginate(page=pagina,
                                                                               per_page=por_pagina,
                                                                               error_out=False)
    return render_template("importar.html", resumen=resumen, historial=paginacion.items,
                           paginacion=paginacion, por_pagina=por_pagina,
                           columnas=importador.COLUMNAS)


# -------------------------------------------------------------- predicciones
@bp.route("/predicciones")
@requiere_rol("Gerente")
def predicciones():
    """Pantalla 3: predicciones, alertas de desabasto y baja rotación (HU06, HU07, HU08)."""
    periodo, filas = predicciones_actuales()
    avisos_pred = (Notificacion.query.filter(Notificacion.id_usuario == current_user.id_usuario,
                                             Notificacion.tipo.in_((avisos.PREDICCION, avisos.DESABASTO)))
                   .order_by(Notificacion.fecha.desc(), Notificacion.id_notificacion).limit(8).all())
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100):
        por_pagina = 15

    def paginar(lista):
        total = len(lista)
        paginas = max((total + por_pagina - 1) // por_pagina, 1)
        actual = min(pagina, paginas)
        inicio = (actual - 1) * por_pagina
        return lista[inicio:inicio + por_pagina], {
            "page": actual,
            "pages": paginas,
            "total": total,
            "has_prev": actual > 1,
            "has_next": actual < paginas,
            "prev_num": actual - 1,
            "next_num": actual + 1,
        }

    filas_pagina, pag_filas = paginar(filas)
    rezagadas_pagina, pag_rezagadas = paginar(baja_rotacion())
    return render_template("predicciones.html", periodo=periodo, filas=filas_pagina,
                           pag_filas=pag_filas, pag_rezagadas=pag_rezagadas,
                           avisos_pred=avisos_pred, rezagadas=rezagadas_pagina,
                           por_pagina=por_pagina, dias=DIAS_BAJA_ROTACION)


@bp.route("/predicciones/actualizar", methods=["POST"])
@requiere_rol("Gerente")
def actualizar_predicciones():
    """Entrena el modelo con el historial actual y regenera las predicciones (HU13)."""
    try:
        r = modulo_predictivo.generar_predicciones(db.engine)
        notificar_predicciones()
        db.session.commit()
        flash(f"Predicciones de {r['periodo']} generadas con {r['algoritmo']} "
              f"(MAE {r['mae']} piezas) para {r['predicciones']} variantes.", "ok")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("views.predicciones"))


def notificar_predicciones() -> None:
    """Avisos al generar predicciones: un resumen y uno por prenda con desabasto previsto."""
    periodo, filas = predicciones_actuales()
    if not filas:
        return
    riesgo = [f for f in filas if f["alerta"]]
    piezas = sum(f["sugerido"] for f in riesgo)
    avisos.notificar(("Gerente",), avisos.PREDICCION,
                     f"Predicciones de {periodo:%m/%Y} listas: {len(riesgo)} prendas con riesgo de "
                     f"desabasto; se sugiere comprar {piezas} piezas.", "/predicciones")
    for f in riesgo[:10]:
        avisos.notificar(("Gerente",), avisos.DESABASTO,
                         f"{f['variante'].etiqueta}: se estiman {f['estimado']} ventas y hay "
                         f"{f['stock']} en tienda + {f['en_camino']} en camino. Comprar {f['sugerido']}.",
                         "/lotes?sugeridas=1", f["variante"].id_variante)


# ------------------------------------------------------------ notificaciones
@bp.route("/notificaciones")
@login_required
def notificaciones():
    """Avisos del usuario. Mientras haya sin leer, el sistema lo trae aquí."""
    sin_leer = avisos.pendientes(current_user)
    leidas_q = (Notificacion.query.filter_by(id_usuario=current_user.id_usuario, leida=True)
                .order_by(Notificacion.fecha.desc()))
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100): por_pagina = 15

    inicio = (pagina - 1) * por_pagina
    fin = inicio + por_pagina
    sin_leer_pagina = sin_leer[inicio:fin]
    leidas_pag = leidas_q.paginate(page=pagina, per_page=por_pagina, error_out=False)
    return render_template("notificaciones.html", sin_leer=sin_leer_pagina,
                           leidas=leidas_pag.items, pag_sin_leer={"page": pagina,
                           "pages": max((len(sin_leer)+por_pagina-1)//por_pagina, 1),
                           "total": len(sin_leer)}, pag_leidas=leidas_pag,
                           por_pagina=por_pagina,
                           siguiente=request.args.get("siguiente", ""))


@bp.route("/notificaciones/leidas", methods=["POST"])
@login_required
def marcar_notificaciones():
    n = avisos.marcar_leidas(current_user)
    db.session.commit()
    if n:
        flash(f"{n} notificaciones marcadas como leídas.", "ok")
    siguiente = request.form.get("siguiente", "")
    if not siguiente.startswith("/") or siguiente.startswith("//") or siguiente.startswith("/notificaciones"):
        siguiente = url_for("views.panel")
    return redirect(siguiente)


# --------------------------------------------------------------------- lotes
def _renglones_formulario(f):
    renglones = {}
    for id_var, cant, costo in zip(f.getlist("variante"), f.getlist("cantidad"), f.getlist("costo")):
        try:
            if id_var and int(cant) > 0 and Decimal(costo) > 0:
                renglones[int(id_var)] = (int(cant), Decimal(costo))
        except (ValueError, ArithmeticError):
            pass
    return renglones


def _recalcular_total_lote(lote: Compra) -> None:
    lote.subtotal = sum((d.cantidad * d.costo_unitario for d in lote.detalles), Decimal(0))
    lote.descuento = lote.descuento if lote.descuento is not None else Decimal(0)
    if lote.descuento > lote.subtotal:
        lote.descuento = lote.subtotal
    lote.total = lote.subtotal - lote.descuento


@bp.route("/lotes", methods=["GET", "POST"])
@requiere_rol("Gerente")
def lotes():
    """Pedidos de mercancía por lote o paquete (control de pedidos obligatorio).

    Al guardar, el lote queda Pendiente (en camino): todavía no suma al stock,
    pero la predicción ya lo toma en cuenta. Con ?sugeridas=1 el formulario se
    llena con las cantidades que recomienda el modelo.
    """
    if request.method == "POST":
        f = request.form
        nombre_prov = f.get("proveedor_nuevo", "").strip()
        if nombre_prov:
            proveedor = Proveedor(nombre=nombre_prov, telefono=f.get("telefono", "").strip() or None)
            db.session.add(proveedor)
            db.session.flush()
        else:
            proveedor = db.session.get(Proveedor, int(f.get("proveedor") or 0))
        renglones = _renglones_formulario(f)
        if proveedor is None or not renglones:
            db.session.rollback()
            flash("Elige un proveedor y al menos una prenda con cantidad y costo.", "error")
            return redirect(url_for("views.lotes"))

        referencia = f.get("referencia", "").strip() or f"Lote {date.today():%d/%m/%Y}"
        lote = Compra(referencia=referencia[:60], fecha=date.today(), estado="Pendiente",
                      subtotal=0, descuento=0, tipo_descuento="Sin descuento",
                      id_proveedor=proveedor.id_proveedor, id_usuario=current_user.id_usuario, total=0)
        for id_var, (cant, costo) in renglones.items():
            lote.detalles.append(DetalleCompra(id_variante=id_var, cantidad=cant, costo_unitario=costo))
        _recalcular_total_lote(lote)
        db.session.add(lote)
        db.session.commit()
        flash(f"{lote.referencia} registrado por ${lote.total:,.2f} ({lote.piezas} piezas). "
              "Cuando llegue la mercancía márcalo como recibido.", "ok")
        return redirect(url_for("views.lote", id_compra=lote.id_compra))

    renglones = []
    if request.args.get("sugeridas"):
        _, filas = predicciones_actuales()
        renglones = [{"id": f["variante"].id_variante, "cantidad": f["sugerido"],
                      "costo": f["variante"].costo} for f in filas if f["sugerido"] > 0][:12]
        ya = {r["id"] for r in renglones}
        for v in Variante.query.filter(Variante.stock <= Variante.stock_minimo).all():
            if v.id_variante not in ya and len(renglones) < 12:
                renglones.append({"id": v.id_variante, "cantidad": v.stock_minimo * 2 - v.stock,
                                  "costo": v.costo})
    renglones += [{"id": None, "cantidad": 0, "costo": ""}] * max(0, 4 - len(renglones))
    estado = request.args.get("estado", "")
    q = Compra.query
    if estado:
        q = q.filter_by(estado=estado)
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100):
        por_pagina = 15
    paginacion = q.order_by(Compra.id_compra.desc()).paginate(page=pagina, per_page=por_pagina,
                                                               error_out=False)
    return render_template(
        "lotes.html", renglones=renglones, estado=estado,
        variantes=Variante.query.join(Producto).order_by(Producto.modelo).all(),
        proveedores=Proveedor.query.order_by(Proveedor.nombre).all(),
        lista=paginacion.items,
        paginacion=paginacion,
        por_pagina=por_pagina,
        conteo=dict(db.session.query(Compra.estado, func.count()).group_by(Compra.estado).all()))


@bp.route("/lotes/<int:id_compra>")
@requiere_rol("Gerente")
def lote(id_compra):
    variantes = (Variante.query.join(Producto).join(Talla).join(Color)
                 .order_by(Producto.modelo, Talla.id_talla, Color.nombre).all())
    proveedores = Proveedor.query.order_by(Proveedor.nombre).all()
    return render_template("lote.html", lote=db.get_or_404(Compra, id_compra),
                           variantes=variantes, proveedores=proveedores, hoy=date.today())


@bp.route("/lotes/<int:id_compra>/editar", methods=["POST"])
@requiere_rol("Gerente")
def editar_lote_completo(id_compra):
    """Edita datos generales del lote y todas sus prendas (modificar, agregar o eliminar)."""
    lote = db.get_or_404(Compra, id_compra)
    if lote.estado != "Pendiente":
        flash("Solo se puede editar un lote en estado Pendiente.", "error")
        return redirect(url_for("views.lote", id_compra=id_compra))

    f = request.form
    referencia = f.get("referencia", "").strip() or lote.referencia
    try:
        fecha_pedido = date.fromisoformat(f.get("fecha") or lote.fecha.isoformat())
    except ValueError:
        flash("La fecha del lote no es válida.", "error")
        return redirect(url_for("views.lote", id_compra=id_compra))

    nombre_prov = f.get("proveedor_nuevo", "").strip()
    if nombre_prov:
        proveedor = Proveedor(nombre=nombre_prov, telefono=f.get("telefono", "").strip() or None)
        db.session.add(proveedor)
        db.session.flush()
    else:
        proveedor = db.session.get(Proveedor, int(f.get("proveedor") or 0))

    if proveedor is None:
        db.session.rollback()
        flash("Selecciona un proveedor válido o ingresa uno nuevo.", "error")
        return redirect(url_for("views.lote", id_compra=id_compra))

    eliminadas = {int(x) for x in f.getlist("eliminar_variante") if x.isdigit()}
    renglones_finales = {}

    for id_orig, id_var, cant, costo in zip(
        f.getlist("item_id_variante"),
        f.getlist("item_variante"),
        f.getlist("item_cantidad"),
        f.getlist("item_costo"),
    ):
        orig_int = int(id_orig) if id_orig and id_orig.isdigit() else None
        if orig_int is not None and orig_int in eliminadas:
            continue
        try:
            var_int = int(id_var)
            cant_int = int(cant)
            costo_dec = Decimal(costo)
            if var_int <= 0 or cant_int <= 0 or costo_dec <= 0:
                raise ValueError
        except (ValueError, ArithmeticError):
            db.session.rollback()
            flash("Revisa las prendas existentes: variante, piezas (> 0) y costo (> 0) son obligatorios.", "error")
            return redirect(url_for("views.lote", id_compra=id_compra))

        if db.session.get(Variante, var_int) is None:
            db.session.rollback()
            flash("Una de las prendas seleccionadas no existe.", "error")
            return redirect(url_for("views.lote", id_compra=id_compra))

        if var_int in renglones_finales:
            prev_cant, _ = renglones_finales[var_int]
            renglones_finales[var_int] = (prev_cant + cant_int, costo_dec)
        else:
            renglones_finales[var_int] = (cant_int, costo_dec)

    for id_var, cant, costo in zip(
        f.getlist("nueva_variante"),
        f.getlist("nueva_cantidad"),
        f.getlist("nueva_costo"),
    ):
        if not id_var and not cant and not costo:
            continue
        try:
            var_int = int(id_var)
            cant_int = int(cant)
            costo_dec = Decimal(costo)
            if var_int <= 0 or cant_int <= 0 or costo_dec <= 0:
                raise ValueError
        except (ValueError, ArithmeticError):
            db.session.rollback()
            flash("En las prendas nuevas indica variante, piezas (> 0) y costo (> 0).", "error")
            return redirect(url_for("views.lote", id_compra=id_compra))

        if db.session.get(Variante, var_int) is None:
            db.session.rollback()
            flash("La prenda nueva seleccionada no existe.", "error")
            return redirect(url_for("views.lote", id_compra=id_compra))

        if var_int in renglones_finales:
            prev_cant, _ = renglones_finales[var_int]
            renglones_finales[var_int] = (prev_cant + cant_int, costo_dec)
        else:
            renglones_finales[var_int] = (cant_int, costo_dec)

    if not renglones_finales:
        db.session.rollback()
        flash("El lote debe conservar al menos una prenda. Si deseas anularlo, usa Cancelar lote.", "error")
        return redirect(url_for("views.lote", id_compra=id_compra))

    lote.referencia = referencia[:60]
    lote.fecha = fecha_pedido
    lote.id_proveedor = proveedor.id_proveedor

    for det in list(lote.detalles):
        db.session.delete(det)
    db.session.flush()

    for var_int, (cant_int, costo_dec) in renglones_finales.items():
        lote.detalles.append(
            DetalleCompra(id_variante=var_int, cantidad=cant_int, costo_unitario=costo_dec)
        )

    _recalcular_total_lote(lote)
    db.session.commit()
    flash(f"{lote.referencia} actualizado (${lote.total:,.2f} · {lote.piezas} piezas).", "ok")
    return redirect(url_for("views.lote", id_compra=id_compra))


@bp.route("/lotes/<int:id_compra>/recibir", methods=["POST"])
@requiere_rol("Gerente")
def recibir_lote(id_compra):
    """La mercancía llegó: se suma al stock y se actualiza el costo de compra."""
    lote = db.get_or_404(Compra, id_compra)
    if lote.estado != "Pendiente":
        flash("Solo se puede recibir un lote pendiente.", "error")
        return redirect(url_for("views.lote", id_compra=id_compra))
    avisos_precio = []
    for d in lote.detalles:
        d.variante.stock += d.cantidad
        d.variante.costo = d.costo_unitario
        if d.variante.precio_venta <= d.costo_unitario:
            avisos_precio.append(d.variante.etiqueta)
    lote.estado, lote.fecha_recepcion = "Recibido", date.today()
    avisos.notificar(("Gerente",), avisos.LOTE,
                     f"{lote.referencia} recibido: {lote.piezas} piezas al inventario. "
                     f"Saldo por pagar a {lote.proveedor.nombre}: ${lote.saldo:,.2f}.",
                     f"/lotes/{lote.id_compra}")
    db.session.commit()
    flash(f"{lote.referencia} recibido; el inventario ya se actualizó.", "ok")
    if avisos_precio:
        flash("Ojo: el costo nuevo ya iguala o supera el precio de venta de "
              + ", ".join(avisos_precio) + ". Ajusta el precio en Precios y ganancias.", "error")
    return redirect(url_for("views.lote", id_compra=id_compra))


@bp.route("/lotes/<int:id_compra>/cancelar", methods=["POST"])
@requiere_rol("Gerente")
def cancelar_lote(id_compra):
    lote = db.get_or_404(Compra, id_compra)
    if lote.estado == "Pendiente":
        lote.estado = "Cancelado"
        db.session.commit()
        flash(f"{lote.referencia} cancelado.", "ok")
    else:
        flash("Solo se cancela un lote que aún no se recibe.", "error")
    return redirect(url_for("views.lote", id_compra=id_compra))


@bp.route("/lotes/<int:id_compra>/pagar", methods=["POST"])
@requiere_rol("Gerente")
def pagar_lote(id_compra):
    """Registra un pago al proveedor. Si cubre el saldo, el lote se cierra como Pagado.

    En efectivo se puede entregar más que el saldo: se aplica solo el saldo y la
    diferencia se registra como cambio que regresa el proveedor. Con transferencia
    o tarjeta el pago debe ser exacto (no mayor al saldo).
    """
    lote = db.get_or_404(Compra, id_compra)
    f = request.form
    metodo = f.get("metodo", "Efectivo")
    try:
        entregado = Decimal(f["monto"]).quantize(Decimal("0.01"))
        fecha = date.fromisoformat(f.get("fecha") or date.today().isoformat())
    except (KeyError, ValueError, ArithmeticError):
        entregado, fecha = Decimal(0), date.today()
    saldo = lote.saldo
    if lote.estado != "Recibido":
        flash("Primero recibe el lote; un lote pagado o cancelado ya no admite pagos.", "error")
    elif entregado <= 0:
        flash("El monto debe ser mayor a 0.", "error")
    elif entregado > saldo and metodo != "Efectivo":
        flash(f"Con {metodo.lower()} el pago no puede ser mayor al saldo (${saldo:,.2f}). "
              "Solo en efectivo se puede entregar más y recibir cambio.", "error")
    else:
        monto = min(entregado, saldo)        # lo que realmente se abona al lote
        cambio = entregado - monto            # lo que el proveedor regresa
        lote.pagos.append(PagoProveedor(fecha=fecha, monto=monto, metodo=metodo,
                                        recibido=entregado if metodo == "Efectivo" else None,
                                        cambio=cambio,
                                        referencia=f.get("referencia", "").strip() or None,
                                        id_usuario=current_user.id_usuario))
        if cambio > 0:
            flash(f"Entregaste ${entregado:,.2f} en efectivo: se aplicaron ${monto:,.2f} "
                  f"y el proveedor te regresa ${cambio:,.2f} de cambio.", "ok")
        if lote.saldo <= 0:
            lote.estado = "Pagado"
            avisos.notificar(("Gerente",), avisos.PAGO,
                             f"{lote.referencia} liquidado: total pagado a {lote.proveedor.nombre} "
                             f"${lote.pagado:,.2f}.", f"/lotes/{lote.id_compra}")
            flash(f"Lote cerrado. Total pagado al proveedor: ${lote.pagado:,.2f}.", "ok")
        else:
            flash(f"Pago de ${monto:,.2f} registrado. Saldo pendiente: ${lote.saldo:,.2f}.", "ok")
        db.session.commit()
    return redirect(url_for("views.lote", id_compra=id_compra))


@bp.route("/lotes/<int:id_compra>/descuento", methods=["POST"])
@requiere_rol("Gerente")
def aplicar_descuento_lote(id_compra):
    lote = db.get_or_404(Compra, id_compra)
    if lote.estado not in ("Pendiente", "Recibido"):
        flash("No se puede modificar el importe de un lote cancelado o ya pagado.", "error")
        return redirect(url_for("views.lote", id_compra=id_compra))
    if lote.pagos:
        flash("Aplica el descuento antes de registrar pagos parciales.", "error")
        return redirect(url_for("views.lote", id_compra=id_compra))
    try:
        porcentaje = Decimal(request.form.get("porcentaje", "0") or "0")
        if porcentaje < 0 or porcentaje > 100:
            raise ValueError
        subtotal = lote.subtotal if lote.subtotal is not None else Decimal(0)
        if subtotal <= 0:
            subtotal = sum((d.cantidad * d.costo_unitario for d in lote.detalles), Decimal(0))
        lote.subtotal = subtotal
        lote.descuento = subtotal * porcentaje / Decimal(100)
        lote.tipo_descuento = request.form.get("tipo_descuento", "Descuento comercial").strip() or "Descuento comercial"
        lote.total = subtotal - lote.descuento
        db.session.commit()
        if porcentaje:
            flash(f"Descuento/pronto pago aplicado: {porcentaje:.2f}% · ahorro ${lote.descuento:,.2f}.", "ok")
        else:
            flash("Se eliminó el descuento del lote.", "ok")
    except (ValueError, ArithmeticError):
        db.session.rollback()
        flash("El porcentaje de descuento debe estar entre 0 y 100.", "error")
    return redirect(url_for("views.lote", id_compra=id_compra))


# --------------------------------------------------------------------- pagos
@bp.route("/pagos")
@requiere_rol("Gerente")
def pagos():
    """Pagos a proveedores: lo que se debe a cada uno y el historial de pagos."""
    resumen = []
    for p in Proveedor.query.order_by(Proveedor.nombre).all():
        lotes_p = Compra.query.filter(Compra.id_proveedor == p.id_proveedor,
                                      Compra.estado.in_(("Recibido", "Pagado"))).all()
        if not lotes_p:
            continue
        comprado = sum((c.total for c in lotes_p), Decimal(0))
        pagado = sum((c.pagado for c in lotes_p), Decimal(0))
        resumen.append({"proveedor": p, "lotes": len(lotes_p), "comprado": comprado,
                        "pagado": pagado, "saldo": comprado - pagado,
                        "abiertos": [c for c in lotes_p if c.estado == "Recibido"]})
    historial = PagoProveedor.query.order_by(PagoProveedor.fecha.desc(),
                                             PagoProveedor.id_pago.desc()).limit(30).all()
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100): por_pagina = 15
    total_resumen = len(resumen)
    pages = max((total_resumen + por_pagina - 1) // por_pagina, 1)
    pagina = min(pagina, pages)
    inicio = (pagina - 1) * por_pagina
    resumen_pagina = resumen[inicio:inicio + por_pagina]
    historial_q = PagoProveedor.query.order_by(PagoProveedor.fecha.desc(), PagoProveedor.id_pago.desc())
    historial_pag = historial_q.paginate(page=pagina, per_page=por_pagina, error_out=False)
    return render_template("pagos.html", resumen=resumen_pagina, historial=historial_pag.items,
                           pag_resumen={"page": pagina, "pages": pages, "total": total_resumen,
                                        "has_prev": pagina > 1, "has_next": pagina < pages,
                                        "prev_num": pagina - 1, "next_num": pagina + 1},
                           pag_historial=historial_pag, por_pagina=por_pagina,
                           saldo_total=sum((r["saldo"] for r in resumen), Decimal(0)))


# ---------------------------------------------------------- precios/ganancias
@bp.route("/precios")
@requiere_rol("Gerente")
def precios():
    """Precio de compra y de venta por prenda, con la ganancia y el margen."""
    modelo = request.args.get("modelo", "").strip()
    q = Variante.query.join(Producto).join(Talla)
    if modelo:
        q = q.filter(Producto.modelo.ilike(f"%{modelo}%"))
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100): por_pagina = 15
    paginacion = q.order_by(Producto.modelo, Talla.id_talla).paginate(page=pagina,
                                                                        per_page=por_pagina,
                                                                        error_out=False)
    return render_template("precios.html", variantes=paginacion.items, paginacion=paginacion,
                           por_pagina=por_pagina, modelo=modelo)


@bp.route("/precios/<int:id_variante>", methods=["POST"])
@requiere_rol("Gerente")
def actualizar_precio(id_variante):
    v = db.get_or_404(Variante, id_variante)
    f = request.form
    try:
        costo, precio = Decimal(f["costo"]), Decimal(f["precio"])
        minimo = int(f.get("stock_minimo", v.stock_minimo))
    except (KeyError, ValueError, ArithmeticError):
        costo = precio = Decimal(0)
        minimo = v.stock_minimo
    if costo <= 0 or precio <= costo or minimo < 0:
        flash("El costo debe ser mayor a 0 y el precio de venta mayor al costo.", "error")
    else:
        v.costo, v.precio_venta, v.stock_minimo = costo, precio, minimo
        avisos.revisar_stock([v])
        db.session.commit()
        flash(f"{v.etiqueta}: compra ${costo:,.2f}, venta ${precio:,.2f}, "
              f"ganancia ${v.ganancia:,.2f} por pieza ({v.margen:.0f}%).", "ok")
    return redirect(url_for("views.precios", modelo=request.args.get("modelo", "")))


# ------------------------------------------------------------------ reportes
def _periodo():
    """Lee el periodo del formulario; por defecto, el mes anterior completo."""
    hoy = date.today()
    fin_def = hoy.replace(day=1) - timedelta(days=1)
    try:
        desde = date.fromisoformat(request.args.get("desde", ""))
        hasta = date.fromisoformat(request.args.get("hasta", ""))
    except ValueError:
        desde, hasta = fin_def.replace(day=1), fin_def
    return (desde, hasta) if desde <= hasta else (hasta, desde)


@bp.route("/reportes")
@requiere_rol("Gerente")
def reportes():
    """Reporte de ventas, desglose de ganancia y pagos del periodo (HU10)."""
    desde, hasta = _periodo()
    r = reportes_mod.resumen_ventas(desde, hasta)
    pagina = max(request.args.get("pagina", 1, type=int), 1)
    por_pagina = request.args.get("por_pagina", 15, type=int)
    if por_pagina not in (10, 25, 50, 100):
        por_pagina = 15

    def pagina_simple(lista):
        total = len(lista)
        pages = max((total + por_pagina - 1) // por_pagina, 1)
        actual = min(pagina, pages)
        inicio = (actual - 1) * por_pagina
        return lista[inicio:inicio + por_pagina], {"page": actual, "pages": pages,
                                                   "total": total, "has_prev": actual > 1,
                                                   "has_next": actual < pages,
                                                   "prev_num": actual - 1,
                                                   "next_num": actual + 1,
                                                   "por_pagina": por_pagina}

    categorias, pag_cat = pagina_simple(r["por_categoria"])
    top, pag_top = pagina_simple(r["top"])
    r["por_categoria"] = categorias
    r["top"] = top
    r["pag_categoria"] = pag_cat
    r["pag_top"] = pag_top
    r["por_pagina"] = por_pagina
    r["desde_texto"] = desde.isoformat()
    r["hasta_texto"] = hasta.isoformat()
    return render_template("reportes.html", r=r)


@bp.route("/reportes/pdf")
@requiere_rol("Gerente")
def reporte_pdf():
    """Descarga el reporte en PDF (RF13)."""
    desde, hasta = _periodo()
    periodo, filas = predicciones_actuales()
    pdf = reportes_mod.generar_pdf(reportes_mod.resumen_ventas(desde, hasta), periodo, filas)
    return Response(pdf, mimetype="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=reporte_gipsy_{desde:%Y%m%d}_{hasta:%Y%m%d}.pdf"})