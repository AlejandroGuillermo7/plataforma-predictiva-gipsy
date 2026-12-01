"""
Módulo de notificaciones.

Crea avisos para los usuarios según su rol y evita duplicados: si un usuario
ya tiene sin leer un aviso del mismo tipo para la misma prenda, no se repite.
Mientras un usuario tenga avisos sin leer, el sistema lo lleva a la pantalla
de notificaciones antes de dejarlo seguir (ver views.forzar_notificaciones).
"""

from datetime import datetime

from . import db
from .models import Notificacion, Rol, Usuario

STOCK_BAJO = "Stock bajo"
DESABASTO = "Desabasto previsto"
PREDICCION = "Predicción"
LOTE = "Lote"
PAGO = "Pago"

ROLES_INVENTARIO = ("Gerente", "Administrador")


def notificar(roles, tipo: str, mensaje: str, enlace=None,
              id_variante: int | None = None) -> int:
    """Crea el aviso para cada usuario activo de los roles indicados. Devuelve cuántos creó.

    `enlace` puede ser un texto o un diccionario {rol: enlace} para que cada rol
    vaya a una pantalla a la que sí tiene acceso.
    """
    destinatarios = (Usuario.query.join(Rol)
                     .filter(Rol.nombre.in_(roles), Usuario.activo.is_(True)).all())
    creadas = 0
    for u in destinatarios:
        if id_variante is not None and Notificacion.query.filter_by(
                id_usuario=u.id_usuario, tipo=tipo, id_variante=id_variante, leida=False).first():
            continue
        destino = enlace.get(u.rol.nombre) if isinstance(enlace, dict) else enlace
        db.session.add(Notificacion(id_usuario=u.id_usuario, tipo=tipo, mensaje=mensaje[:255],
                                    enlace=destino, id_variante=id_variante))
        creadas += 1
    return creadas


def revisar_stock(variantes) -> int:
    """Avisa al gerente y al administrador de las prendas que quedaron en stock bajo."""
    creadas = 0
    for v in variantes:
        if v.stock_bajo:
            texto = "se agotó" if v.stock == 0 else f"quedan {v.stock} piezas (mínimo {v.stock_minimo})"
            creadas += notificar(ROLES_INVENTARIO, STOCK_BAJO, f"{v.etiqueta}: {texto}.",
                                 {"Gerente": "/lotes?sugeridas=1", "Administrador": "/inventario"},
                                 v.id_variante)
    return creadas


def pendientes(usuario) -> list:
    return (Notificacion.query.filter_by(id_usuario=usuario.id_usuario, leida=False)
            .order_by(Notificacion.fecha.desc()).all())


def contar_pendientes(usuario) -> int:
    return Notificacion.query.filter_by(id_usuario=usuario.id_usuario, leida=False).count()


def marcar_leidas(usuario) -> int:
    ahora = datetime.now()
    filas = Notificacion.query.filter_by(id_usuario=usuario.id_usuario, leida=False).all()
    for n in filas:
        n.leida, n.fecha_lectura = True, ahora
    return len(filas)
