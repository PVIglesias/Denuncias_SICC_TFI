import logging

from . import db
from .matching import normalizar_documento
from .personas_store import evaluar_persona, indexar_persona
from .relaciones import actualizar_mismo_hecho
from .repositorio_coincidencias import insertar_posibles

logger = logging.getLogger(__name__)

# Las dos personas que trae una denuncia. Las dos pasan por las mismas reglas de matching.
_ROLES = ("denunciado", "denunciante")


def guardar_denuncia(datos: dict, relato_completo: str, correo: dict, requiere_revision: bool = False,
                     huella: str | None = None) -> int:
    """Guarda una denuncia, aunque tenga datos incompletos. Para el denunciado y el denunciante:
    si ya existe como persona (documento idéntico, o muy parecido con nombre parecido) se la
    reutiliza; si no, se crea. Si solo se parece en parte, se crea una persona nueva, se registran
    los candidatos en posibles_coincidencias y la denuncia queda para revisión. Si no hay datos que
    identifiquen a una persona, no se crea. Si ya hay una denuncia con el mismo expediente, esta se
    guarda como ampliación. (Los duplicados se controlan antes: ver duplicados.py.)
    Devuelve el id de la denuncia."""
    decisiones = _decidir_personas(datos)
    if any(d["accion"] == "posibles" for d in decisiones.values()):
        requiere_revision = True

    nuevas: list[tuple[int, dict]] = []
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            correo_id = _guardar_correo(cur, correo)
            original_id = _buscar_original(cur, datos["denuncia"].get("expediente_sac"))
            denuncia_id = _guardar_registro_denuncia(
                cur, correo_id, datos["denuncia"], relato_completo, requiere_revision, huella, original_id
            )
            for rol, decision in decisiones.items():
                persona = datos[rol]
                if decision["accion"] == "unir":
                    persona_id = decision["unir_con"]
                    _completar_persona(cur, persona_id, persona)
                else:
                    persona_id = _crear_persona(cur, persona)
                    nuevas.append((persona_id, persona))
                _guardar_participacion(cur, persona_id, denuncia_id, rol, persona)
                if decision["accion"] == "posibles":
                    insertar_posibles(cur, denuncia_id, persona_id, decision["posibles"])
            _guardar_indicadores(cur, denuncia_id, datos["indicadores"], datos["grupo_familiar"])
            if original_id is not None:
                logger.info("La denuncia %s es una ampliación de la %s (mismo expediente)", denuncia_id, original_id)
                _revisar_ampliacion(cur, denuncia_id, original_id)
            actualizar_mismo_hecho(cur)
        conn.commit()
    finally:
        conn.close()

    # Se indexa recién después de guardar, para no dejar en Chroma a alguien que no quedó en la base.
    for persona_id, persona in nuevas:
        try:
            indexar_persona(persona_id, persona)
        except Exception:
            logger.exception("La denuncia %s quedó guardada, pero no se pudo indexar a la persona %s en Chroma",
                             denuncia_id, persona_id)
    return denuncia_id


def _decidir_personas(datos: dict) -> dict[str, dict]:
    """{rol: decisión de matching} solo para las personas que se pueden identificar."""
    decisiones = {}
    for rol in _ROLES:
        persona = datos[rol]
        if not any(persona.get(campo) for campo in ("apellido", "nombre", "documento")):
            continue
        decisiones[rol] = evaluar_persona(persona)

    # En una denuncia, denunciado y denunciante son dos personas distintas: si las reglas llevan a
    # los dos a la misma persona guardada, no se une la segunda sola.
    denunciado, denunciante = decisiones.get("denunciado"), decisiones.get("denunciante")
    if (denunciado and denunciante and denunciado["accion"] == "unir"
            and denunciante["accion"] == "unir" and denunciado["unir_con"] == denunciante["unir_con"]):
        decisiones["denunciante"] = {
            "accion": "posibles", "unir_con": None,
            "posibles": [{"id": denunciado["unir_con"], "puntaje": None, "documento": None, "nombre": None,
                          "domicilio": None,
                          "motivo": "denunciado y denunciante de la misma denuncia coinciden con una misma persona"}],
        }

    for rol, decision in decisiones.items():
        if decision["accion"] == "posibles":
            logger.warning("El %s se parece a personas ya guardadas sin alcanzar para unirlo: %s",
                           rol, [(p["id"], p["motivo"]) for p in decision["posibles"]])
    return decisiones


def _guardar_correo(cur, correo: dict) -> int:
    cur.execute(
        """INSERT INTO correos_recibidos (remitente, asunto, cuerpo_mail, fecha_recibido)
           VALUES (%s, %s, %s, %s) RETURNING id""",
        (correo.get("remitente"), correo.get("asunto"), correo.get("cuerpo_mail"), correo.get("fecha_recibido")),
    )
    return cur.fetchone()[0]


def _crear_persona(cur, persona: dict) -> int:
    cur.execute(
        """INSERT INTO personas (apellido, nombre, dni, edad, telefono, domicilio, origen)
           VALUES (%s, %s, %s, %s, %s, %s, 'denuncia') RETURNING id""",
        (persona.get("apellido"), persona.get("nombre"), normalizar_documento(persona.get("documento")),
         persona.get("edad"), persona.get("telefono"), persona.get("domicilio")),
    )
    return cur.fetchone()[0]


def _completar_persona(cur, persona_id: int, persona: dict) -> None:
    """Al reutilizar una persona: completa solo lo que estaba vacío (nunca pisa) y, si el documento
    vino escrito distinto, lo anota como variante."""
    dni = normalizar_documento(persona.get("documento"))
    cur.execute(
        """UPDATE personas SET
               apellido = COALESCE(apellido, %(apellido)s),
               nombre = COALESCE(nombre, %(nombre)s),
               edad = COALESCE(edad, %(edad)s),
               telefono = COALESCE(telefono, %(telefono)s),
               domicilio = COALESCE(domicilio, %(domicilio)s),
               dni = COALESCE(dni, %(dni)s::text),
               dni_variantes = CASE
                   WHEN %(dni)s::text IS NOT NULL AND dni IS NOT NULL AND dni <> %(dni)s::text
                        AND NOT (%(dni)s::text = ANY(dni_variantes))
                   THEN array_append(dni_variantes, %(dni)s::text)
                   ELSE dni_variantes END
           WHERE id = %(id)s""",
        {"id": persona_id, "dni": dni,
         **{c: persona.get(c) for c in ("apellido", "nombre", "edad", "telefono", "domicilio")}},
    )


def _guardar_participacion(cur, persona_id: int, denuncia_id: int, rol: str, persona: dict) -> None:
    cur.execute(
        """INSERT INTO participaciones (persona_id, denuncia_id, rol, rol_detalle, vinculo_con_denunciado)
           VALUES (%s, %s, %s, %s, %s)""",
        (persona_id, denuncia_id, rol, persona.get("rol"), persona.get("vinculo_con_denunciado")),
    )


def _guardar_registro_denuncia(cur, correo_id: int, denuncia: dict, relato_completo: str,
                               requiere_revision: bool, huella: str | None, ampliacion_de: int | None) -> int:
    cur.execute(
        """INSERT INTO denuncias
           (correo_id, expediente_sac, expediente_n, unidad_judicial, fecha_hechos, fecha_denuncia,
            localidad, relato_completo, requiere_revision, huella, ampliacion_de)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (correo_id, denuncia.get("expediente_sac"), denuncia.get("expediente_n"),
         denuncia.get("unidad_judicial"), denuncia.get("fecha_hechos"), denuncia.get("fecha_denuncia"),
         denuncia.get("localidad"), relato_completo, requiere_revision, huella, ampliacion_de),
    )
    return cur.fetchone()[0]


def _buscar_original(cur, expediente: str | None) -> int | None:
    """La primera denuncia de ese expediente (la que no es ampliación de otra), si existe."""
    if not expediente:
        return None
    cur.execute("SELECT id FROM denuncias WHERE expediente_sac = %s AND ampliacion_de IS NULL ORDER BY id LIMIT 1",
                (expediente,))
    fila = cur.fetchone()
    return fila[0] if fila else None


def _revisar_ampliacion(cur, denuncia_id: int, original_id: int) -> None:
    """Una ampliación debería tener al mismo denunciado. Si no (por ejemplo, un número de expediente
    mal leído), se marca para revisión."""
    cur.execute(
        """SELECT COUNT(DISTINCT persona_id) FROM participaciones
           WHERE rol = 'denunciado' AND denuncia_id IN (%s, %s)""",
        (denuncia_id, original_id),
    )
    if cur.fetchone()[0] > 1:
        cur.execute("UPDATE denuncias SET requiere_revision = TRUE WHERE id = %s", (denuncia_id,))
        logger.warning("La denuncia %s tiene el expediente de la %s pero otro denunciado: queda para revisión",
                       denuncia_id, original_id)


def _guardar_indicadores(cur, denuncia_id: int, indicadores: dict, grupo_familiar: dict):
    cur.execute(
        """INSERT INTO indicadores_gravedad
           (denuncia_id, armas_mencionadas, golpes_hechos_anteriores, lesiones_previas,
            denuncias_previas, salud_mental, boton_antipanico, consumo_sustancias,
            clase_violencia, cantidad_hijos, hijos_en_comun)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (denuncia_id, indicadores.get("armas_mencionadas"), indicadores.get("golpes_hechos_anteriores"),
         indicadores.get("lesiones_previas"), indicadores.get("denuncias_previas"), indicadores.get("salud_mental"),
         indicadores.get("boton_antipanico"), indicadores.get("consumo_sustancias"),
         indicadores.get("clase_violencia"), grupo_familiar.get("cantidad_hijos"), grupo_familiar.get("hijos_en_comun")),
    )
