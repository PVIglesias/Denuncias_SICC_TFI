from psycopg2.extras import Json

from . import db


def guardar_analisis(denuncia_id: int, chroma_uid: str, analisis: dict) -> None:
    """Guarda el reporte de indicadores y la auditoria de cada consulta al modelo."""
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE denuncias SET chroma_uid = %s, resumen = %s WHERE id = %s",
                        (chroma_uid, analisis.get("resumen"), denuncia_id))

            for indicador, resultado in analisis["indicadores"].items():
                cur.execute(
                    """INSERT INTO reporte_indicadores
                       (denuncia_id, indicador, presente, cantidad_menciones, valor, menciones,
                        camino1_presente, coincide)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (denuncia_id, indicador, resultado["presente"], resultado["cantidad"],
                     resultado["valor"], Json(resultado["menciones"]),
                     resultado.get("camino1_presente"), resultado.get("coincide")),
                )

            for entrada in analisis["auditoria"]:
                cur.execute(
                    """INSERT INTO auditoria_ia
                       (denuncia_id, indicador, modelo, prompt, fragmentos_recuperados, respuesta, error)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    (denuncia_id, entrada["indicador"], entrada["modelo"], entrada["prompt"],
                     Json(entrada["fragmentos"]), _json(entrada["respuesta"]), entrada["error"]),
                )
        conn.commit()
    finally:
        conn.close()


def _json(valor):
    return Json(valor) if valor is not None else None
