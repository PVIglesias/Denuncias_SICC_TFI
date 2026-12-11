"""Relaciones entre expedientes del mismo hecho (por ejemplo, la causa penal y la de Violencia Familiar).

El SAC no informa de qué denuncia nace un expediente de Violencia Familiar (VF). La regla (la de la
maqueta del grupo) lo deduce por personas y fecha. Es código común, sin IA.
"""
import logging

logger = logging.getLogger(__name__)

_DIAS_MAXIMOS = 7   # el expediente de VF empieza entre 0 y 7 días después de la denuncia penal


def relacionar(cur, expediente: str, paralelo: str, criterio: str, estado: str = "confirmada") -> bool:
    """Guarda la relación si no existía (en cualquiera de los dos sentidos). True si la creó."""
    if expediente == paralelo:
        return False
    cur.execute(
        """SELECT 1 FROM relaciones_expedientes
           WHERE (expediente = %(a)s AND paralelo = %(b)s) OR (expediente = %(b)s AND paralelo = %(a)s)""",
        {"a": expediente, "b": paralelo},
    )
    if cur.fetchone():
        return False
    cur.execute(
        "INSERT INTO relaciones_expedientes (expediente, paralelo, criterio, estado) VALUES (%s, %s, %s, %s)",
        (expediente, paralelo, criterio, estado),
    )
    return True


def actualizar_mismo_hecho(cur) -> list[tuple[str, str, str]]:
    """Para cada expediente de VF que no tiene denuncia propia ni relación, busca la denuncia penal de
    la que nace: mismo denunciado (y misma persona protegida, si el SAC la informa) en los 7 días
    previos. Con una sola candidata se relacionan; con varias NO se elige: quedan "por revisar".
    Se puede llamar las veces que haga falta, sin importar si llegó primero la denuncia o el expediente.
    Devuelve las relaciones nuevas como (expediente de la denuncia, expediente de VF, estado)."""
    cur.execute(
        """SELECT DISTINCT ON (e.nro) e.nro, o.fecha_firma, o.persona_afectada_id, o.persona_protegida_id
           FROM expedientes e
           JOIN operaciones_sac o ON o.expediente_nro = e.nro
           WHERE e.fuero LIKE 'Violencia%%' AND o.fecha_firma IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM denuncias d WHERE d.expediente_sac = e.nro)
             AND NOT EXISTS (SELECT 1 FROM relaciones_expedientes r WHERE r.expediente = e.nro OR r.paralelo = e.nro)
           ORDER BY e.nro, o.fecha_firma, o.id_operacion""",
    )
    nuevas = []
    for nro, inicio, afectada, protegida in cur.fetchall():
        cur.execute(
            """SELECT DISTINCT d.expediente_sac FROM denuncias d
               WHERE d.ampliacion_de IS NULL AND d.expediente_sac IS NOT NULL
                 AND d.unidad_judicial ILIKE 'UNIDAD JUDICIAL%%'          -- denuncia penal
                 AND %(inicio)s - d.fecha_denuncia BETWEEN 0 AND %(dias)s
                 AND EXISTS (SELECT 1 FROM participaciones p WHERE p.denuncia_id = d.id
                             AND p.rol = 'denunciado' AND p.persona_id = %(afectada)s)
                 AND (%(protegida)s::int IS NULL OR EXISTS (SELECT 1 FROM participaciones p
                             WHERE p.denuncia_id = d.id AND p.rol = 'denunciante' AND p.persona_id = %(protegida)s::int))
               ORDER BY 1""",
            {"inicio": inicio, "dias": _DIAS_MAXIMOS, "afectada": afectada, "protegida": protegida},
        )
        candidatas = [fila[0] for fila in cur.fetchall()]
        estado = "confirmada" if len(candidatas) == 1 else "por revisar"
        for penal in candidatas:
            if relacionar(cur, penal, nro, "personas y fecha", estado):
                nuevas.append((penal, nro, estado))
    for penal, vf, estado in nuevas:
        logger.info("Mismo hecho (%s): expediente %s y expediente de VF %s", estado, penal, vf)
    return nuevas
