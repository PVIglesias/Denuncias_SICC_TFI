"""Carga en la base las operaciones comunicadas por el SAC (archivo CSV).

    python -m src.importar_sac RUTA_AL_CSV                 # carga solo las filas de "historial"
    python -m src.importar_sac RUTA_AL_CSV --ingreso 1     # simula que llega el "ingreso 1"
    python -m src.importar_sac RUTA_AL_CSV --ingreso 1 2   # varios, en el orden indicado

Se puede correr las veces que haga falta: una operación ya registrada (mismo id) no se duplica.
Las personas se reconocen por DNI exacto (el SAC es una fuente confiable). No usa IA.
"""
import argparse
import csv
import logging
from pathlib import Path

from . import db
from .duplicados import registrar_descarte
from .matching import normalizar_documento
from .personas_store import indexar_persona
from .relaciones import actualizar_mismo_hecho

logger = logging.getLogger(__name__)

_COLUMNAS = {
    "id_operacion", "nro_expediente", "fuero", "organismo", "caratula", "codigo_operacion", "operacion",
    "dni_afectado", "apellido_afectado", "nombres_afectado", "dni_protegido", "apellido_protegido",
    "nombres_protegido", "fecha_firma", "fecha_notificacion", "fecha_vencimiento", "prorroga_de",
    "cancela_a", "detalle", "momento_en_simulacion",
}


def leer_csv(ruta: Path) -> list[dict]:
    with open(ruta, encoding="utf-8-sig", newline="") as archivo:
        lector = csv.DictReader(archivo)
        faltan = _COLUMNAS - set(lector.fieldnames or [])
        if faltan:
            raise ValueError(f"Al archivo le faltan columnas: {', '.join(sorted(faltan))}")
        return [{k: (v or "").strip() for k, v in fila.items() if k} for fila in lector]


def seleccionar(filas: list[dict], ingresos: list[int] | None = None) -> list[dict]:
    """Sin ingresos: las filas de historial. Con ingresos: esas filas, en el orden pedido."""
    if not ingresos:
        return [f for f in filas if f["momento_en_simulacion"] == "historial"]
    elegidas = []
    for numero in ingresos:
        del_ingreso = [f for f in filas if f["momento_en_simulacion"] == f"ingreso {numero}"]
        if not del_ingreso:
            raise ValueError(f"El archivo no tiene ninguna operación para el ingreso {numero}")
        elegidas += del_ingreso
    return elegidas


def importar(filas: list[dict], registrar_repetidas: bool = False) -> dict:
    """Registra las operaciones. Con `registrar_repetidas` (cuando se simula que llega una novedad),
    las que ya estaban quedan anotadas en "descartes"; al recargar el historial no hace falta.
    Devuelve {"nuevas": [...ids], "repetidas": [...ids], "con_cambios": [...ids], "personas_nuevas": n},
    donde "con_cambios" son repetidas que llegaron con datos distintos a los guardados."""
    resumen = {"nuevas": [], "repetidas": [], "con_cambios": [], "personas_nuevas": 0}
    conn = db.get_connection()
    try:
        for fila in filas:
            a_indexar: list[tuple[int, dict]] = []
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT codigo, expediente_nro, fecha_firma::text, fecha_notificacion::text,
                              fecha_vencimiento::text
                       FROM operaciones_sac WHERE id_operacion = %s""",
                    (fila["id_operacion"],),
                )
                guardada = cur.fetchone()
                if guardada:
                    resumen["repetidas"].append(fila["id_operacion"])
                    cambios = _diferencias(guardada, fila)
                    if cambios:
                        resumen["con_cambios"].append(fila["id_operacion"])
                    if registrar_repetidas or cambios:
                        motivo = "La operación ya estaba registrada (mismo id)."
                        if cambios:
                            motivo += f" ATENCIÓN: llegó con datos distintos ({', '.join(cambios)}); no se modificó."
                        registrar_descarte(cur, "operación SAC", fila["id_operacion"], motivo)
                else:
                    resumen["personas_nuevas"] += _registrar(cur, fila, a_indexar)
                    resumen["nuevas"].append(fila["id_operacion"])
                    actualizar_mismo_hecho(cur)
            conn.commit()   # una operación por transacción: una fila mala no deshace las anteriores
            for persona_id, ficha in a_indexar:
                try:
                    indexar_persona(persona_id, ficha)
                except Exception:
                    logger.exception("No se pudo indexar a la persona %s en Chroma", persona_id)
    finally:
        conn.close()
    return resumen


def _diferencias(guardada: tuple, fila: dict) -> list[str]:
    columnas = ("codigo_operacion", "nro_expediente", "fecha_firma", "fecha_notificacion", "fecha_vencimiento")
    return [columna for columna, valor in zip(columnas, guardada) if (valor or "") != fila[columna]]


def _registrar(cur, fila: dict, a_indexar: list) -> int:
    cur.execute(
        """INSERT INTO expedientes (nro, fuero, organismo, caratula) VALUES (%s, %s, %s, %s)
           ON CONFLICT (nro) DO NOTHING""",
        (fila["nro_expediente"], fila["fuero"] or None, fila["organismo"] or None, fila["caratula"] or None),
    )
    nuevas = 0
    ids = {}
    for tipo, rol in (("afectado", "afectado"), ("protegido", "protegido")):
        if not fila[f"dni_{tipo}"] and not fila[f"apellido_{tipo}"]:
            ids[tipo] = None
            continue
        persona_id, creada, ficha = _persona_sac(
            cur, fila[f"dni_{tipo}"], fila[f"apellido_{tipo}"], fila[f"nombres_{tipo}"]
        )
        nuevas += creada
        ids[tipo] = persona_id
        a_indexar.append((persona_id, ficha))
        cur.execute(
            """INSERT INTO participaciones (persona_id, expediente_nro, rol) VALUES (%s, %s, %s)
               ON CONFLICT (persona_id, expediente_nro, rol) DO NOTHING""",
            (persona_id, fila["nro_expediente"], rol),
        )
    if ids["afectado"] is None:
        raise ValueError(f"La operación {fila['id_operacion']} no indica a la persona afectada")

    cur.execute(
        """INSERT INTO operaciones_sac
           (id_operacion, expediente_nro, codigo, operacion, persona_afectada_id, persona_protegida_id,
            fecha_firma, fecha_notificacion, fecha_vencimiento, prorroga_de, cancela_a, detalle)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (fila["id_operacion"], fila["nro_expediente"], fila["codigo_operacion"], fila["operacion"] or None,
         ids["afectado"], ids["protegido"], fila["fecha_firma"] or None, fila["fecha_notificacion"] or None,
         fila["fecha_vencimiento"] or None,
         [x.strip() for x in fila["prorroga_de"].split(";") if x.strip()] or None,
         fila["cancela_a"] or None, fila["detalle"] or None),
    )
    return nuevas


def _persona_sac(cur, dni_escrito: str, apellido: str, nombres: str) -> tuple[int, int, dict]:
    """Busca por DNI exacto (primero el principal, después las variantes) o crea la persona.
    Devuelve (id, 1 si se creó y 0 si ya estaba, ficha para indexar)."""
    dni = normalizar_documento(dni_escrito)
    fila = None
    if dni:
        cur.execute(
            """SELECT id, domicilio FROM personas WHERE dni = %s OR %s = ANY(dni_variantes)
               ORDER BY (dni = %s) DESC NULLS LAST, id LIMIT 1""",
            (dni, dni, dni),
        )
        fila = cur.fetchone()
    if fila:
        persona_id, domicilio = fila
        # El SAC es confiable: su forma de escribir el nombre reemplaza a la de la denuncia.
        cur.execute("UPDATE personas SET apellido = COALESCE(%s, apellido), nombre = COALESCE(%s, nombre) "
                    "WHERE id = %s RETURNING apellido, nombre, dni", (apellido or None, nombres or None, persona_id))
        apellido_final, nombre_final, dni_final = cur.fetchone()
        return persona_id, 0, {"apellido": apellido_final, "nombre": nombre_final,
                               "documento": dni_final, "domicilio": domicilio}
    cur.execute(
        "INSERT INTO personas (apellido, nombre, dni, origen) VALUES (%s, %s, %s, 'SAC') RETURNING id",
        (apellido or None, nombres or None, dni),
    )
    return cur.fetchone()[0], 1, {"apellido": apellido or None, "nombre": nombres or None, "documento": dni}


def main() -> None:
    argumentos = argparse.ArgumentParser(description="Importa las operaciones del SAC desde un CSV.")
    argumentos.add_argument("csv", type=Path, help="ruta al archivo sac_operaciones.csv")
    argumentos.add_argument("--ingreso", type=int, nargs="+", help="números de ingreso a simular")
    opciones = argumentos.parse_args()

    resumen = importar(seleccionar(leer_csv(opciones.csv), opciones.ingreso),
                       registrar_repetidas=bool(opciones.ingreso))
    print(f"Operaciones nuevas: {len(resumen['nuevas'])}  {', '.join(resumen['nuevas'])}")
    if resumen["repetidas"]:
        print(f"Ya estaban registradas (no se duplican): {', '.join(resumen['repetidas'])}")
    if resumen["con_cambios"]:
        print(f"ATENCIÓN, llegaron con datos distintos y no se modificaron (ver tabla descartes): "
              f"{', '.join(resumen['con_cambios'])}")
    print(f"Personas nuevas: {resumen['personas_nuevas']}")


if __name__ == "__main__":
    main()
