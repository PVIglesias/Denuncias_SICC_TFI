def insertar_posibles(cur, denuncia_id: int, persona_id: int, posibles: list[dict]) -> int:
    """Inserta, dentro de la misma transacción que guarda la denuncia, las personas parecidas que no
    se unieron solas. `persona_id` es la persona creada con esta denuncia y `posibles` la lista que
    devuelve matching.decidir() (cada elemento trae el id de la persona candidata).
    Devuelve cuántas filas se guardaron."""
    guardadas = 0
    for p in posibles:
        cur.execute(
            """INSERT INTO posibles_coincidencias
               (denuncia_id, persona_id, persona_candidata_id, puntaje, documento,
                similitud_nombre, similitud_domicilio, motivo)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (denuncia_id, persona_id, persona_candidata_id) DO NOTHING""",
            (denuncia_id, persona_id, p["id"], p["puntaje"], p["documento"],
             p["nombre"], p["domicilio"], p["motivo"]),
        )
        guardadas += cur.rowcount
    return guardadas
