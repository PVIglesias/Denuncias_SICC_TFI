import re
from datetime import date
#los nombres exactos de las secciones a buscar, y un diccionario que traduce "cómo está escrito en el documento" → "cómo lo vamos a llamar en nuestro sistema"
# De los dos primeros se busca solo el comienzo del titulo (sin el "/S" final): el OCR a veces
# lee ese final mal (por ejemplo "DENUNCIANTESS") y se perdia la seccion entera.
_SECCION_DENUNCIADO = "DATOS DEL/LOS DENUNCIADO"
_SECCION_DENUNCIANTE = "DATOS DEL/LOS DENUNCIANTE"
_SECCION_GRUPO_FAMILIAR = "COMPOSICIÓN DEL GRUPO FAMILIAR"
_SECCION_INDICADORES = "INDICADORES DE GRAVEDAD Y CONTEXTO"

_CAMPOS_PERSONA = {
    "Apellidos y Nombres": "apellido_nombre",
    "Documento": "documento",
    "Edad": "edad",
    "Teléfono": "telefono",
    "Domicilio Actual": "domicilio",
}

_CAMPOS_DENUNCIANTE_EXTRA = {
    "Rol": "rol",
    "Vínculo con el denunciado": "vinculo_con_denunciado",
}

_CAMPOS_GRUPO_FAMILIAR = {
    "El/la denunciante vive con": "convivencia",
    "Cantidad de hijos/as": "cantidad_hijos",
    "Hijos en común con el agresor": "hijos_en_comun",
}

_CAMPOS_INDICADORES = {
    "Armas de fuego u otras armas mencionadas": "armas_mencionadas",
    "Golpes con el propio cuerpo en hechos anteriores": "golpes_hechos_anteriores",
    "Lesiones previas": "lesiones_previas",
    "Denuncias previas a esta persona": "denuncias_previas",
    "Salud mental mencionada": "salud_mental",
    "Botón antipánico": "boton_antipanico",
    "Consumo de sustancias mencionado": "consumo_sustancias",
    "Clase de violencia": "clase_violencia",
    "Gravedad": "gravedad",
}

_RE_EXPEDIENTE_SAC = re.compile(r"EXPEDIENTE SAC:\s*(\S+)")
_RE_EXPEDIENTE_N = re.compile(r"Expediente N[°º]\s*(\S+)")
# El encabezado se busca sobre el texto con los saltos de linea convertidos en espacios, porque
# en los PDF la frase queda cortada en varios renglones. El año puede venir con 4 o con 2 digitos.
_RE_ENCABEZADO = re.compile(
    r"En la ciudad de (?P<localidad>[^,]+), siendo el d[ií]a (?P<fecha>\d{2}/\d{2}/(?:\d{4}|\d{2})), "
    r"a las (?P<hora>\d{2}:\d{2}) hs, comparece ante esta (?P<unidad_judicial>.+?)"
    r" una persona que dijo llamarse"
)

#Lee cada parte por separado: si falta una sección (por ejemplo la de indicadores), igual se aprovecha todo lo demás.
def extraer_datos_estructurados(texto: str) -> dict | None:
    """Extrae lo que se pueda leer por reglas: el encabezado (expediente, fecha, localidad, unidad
    judicial), los datos de las personas y los indicadores. Cada parte es independiente.
    "secciones" indica cuales trae el documento. Lo que no esta queda como diccionario vacio.
    Devuelve None solo si no se pudo leer nada (hay que usar el Camino 2 para todo)."""
    tiene_datos_personas = _SECCION_DENUNCIADO in texto
    tiene_indicadores = _SECCION_INDICADORES in texto

    denunciado, denunciante, grupo_familiar, indicadores = {}, {}, {}, {}

    if tiene_datos_personas:
        seccion_denunciado = _extraer_seccion(texto, _SECCION_DENUNCIADO, _SECCION_DENUNCIANTE)
        seccion_denunciante = _extraer_seccion(texto, _SECCION_DENUNCIANTE, _SECCION_GRUPO_FAMILIAR)
        seccion_grupo = _extraer_seccion(texto, _SECCION_GRUPO_FAMILIAR, _SECCION_INDICADORES)

        denunciado = _extraer_persona(seccion_denunciado)
        denunciante = _extraer_persona(seccion_denunciante)
        denunciante.update(_extraer_campos(seccion_denunciante, _CAMPOS_DENUNCIANTE_EXTRA))

        campos_grupo = _extraer_campos(seccion_grupo, _CAMPOS_GRUPO_FAMILIAR)
        grupo_familiar = {
            "convivencia": campos_grupo["convivencia"],
            "cantidad_hijos": _a_entero(campos_grupo["cantidad_hijos"]),
            "hijos_en_comun": _a_booleano(campos_grupo["hijos_en_comun"]),
        }

    if tiene_indicadores:
        # Solo si la seccion existe: si no, no hay que inventar "No" ni una lista de violencias vacia.
        indicadores = _extraer_indicadores(_extraer_seccion(texto, _SECCION_INDICADORES, None))

    texto_corrido = " ".join(texto.split())
    encabezado = _RE_ENCABEZADO.search(texto_corrido)

    denuncia = {
        "expediente_sac": _buscar_grupo(_RE_EXPEDIENTE_SAC, texto),
        "expediente_n": _buscar_grupo(_RE_EXPEDIENTE_N, texto),
        "unidad_judicial": encabezado.group("unidad_judicial").strip() if encabezado else None,
        "localidad": encabezado.group("localidad").strip() if encabezado else None,
        "fecha_denuncia": _a_fecha(encabezado.group("fecha")) if encabezado else None,
        "fecha_hechos": None,  # No viene en formato Etiqueta:valor -> lo resuelve el Camino 2
    }

    if not tiene_datos_personas and not tiene_indicadores and not any(denuncia.values()):
        return None

    return {
        "denunciado": denunciado,
        "denunciante": denunciante,
        "grupo_familiar": grupo_familiar,
        "indicadores": indicadores,
        "denuncia": denuncia,
        "secciones": {"datos_personas": tiene_datos_personas, "indicadores": tiene_indicadores},
    }


def _extraer_seccion(texto: str, inicio: str, fin: str | None) -> str:
    idx_inicio = texto.find(inicio)
    if idx_inicio == -1:
        return ""
    idx_inicio += len(inicio)
    idx_fin = texto.find(fin, idx_inicio) if fin else -1
    if idx_fin == -1:
        idx_fin = len(texto)
    return texto[idx_inicio:idx_fin]

#le pasás un pedazo de texto y un diccionario de etiquetas a buscar, y te devuelve los valores encontrados.
def _extraer_campos(seccion: str, campos: dict) -> dict:
    resultado = {}
    for etiqueta, nombre in campos.items():
        patron = re.escape(etiqueta) + r":\s*(.+)"
        match = re.search(patron, seccion)
        resultado[nombre] = match.group(1).strip() if match else None
    return resultado

#específico para denunciado/denunciante
def _extraer_persona(seccion: str) -> dict:
    campos = _extraer_campos(seccion, _CAMPOS_PERSONA)
    apellido, nombre = _separar_apellido_nombre(campos.pop("apellido_nombre"))
    campos["apellido"] = apellido
    campos["nombre"] = nombre
    campos["edad"] = _a_entero(campos["edad"])
    return campos

#especifico para los indicadores de gravedad
def _extraer_indicadores(seccion: str) -> dict:
    campos = _extraer_campos(seccion, _CAMPOS_INDICADORES)
    clase_violencia = campos["clase_violencia"] or ""
    return {
        "armas_mencionadas": _a_booleano(campos["armas_mencionadas"]),
        "golpes_hechos_anteriores": _a_booleano(campos["golpes_hechos_anteriores"]),
        "lesiones_previas": _a_booleano(campos["lesiones_previas"]),
        "denuncias_previas": _a_booleano(campos["denuncias_previas"]),
        "salud_mental": _a_booleano(campos["salud_mental"]),
        "boton_antipanico": campos["boton_antipanico"],
        "consumo_sustancias": _a_booleano(campos["consumo_sustancias"]),
        "clase_violencia": [c.strip() for c in clase_violencia.split(";") if c.strip()],
        "gravedad": campos["gravedad"],
    }


def _separar_apellido_nombre(texto: str | None) -> tuple[str | None, str | None]:
    if not texto:
        return None, None
    if "," in texto:
        apellido, nombre = texto.split(",", 1)
        return apellido.strip(), nombre.strip()
    return texto.strip(), None


def _a_booleano(valor: str | None) -> bool | None:
    if valor is None:
        return None
    return valor.strip().lower() in ("sí", "si")


def _a_entero(valor: str | None) -> int | None:
    if not valor:
        return None
    match = re.search(r"\d+", valor)
    return int(match.group()) if match else None


def _a_fecha(valor: str | None) -> str | None:
    """'23/11/2026' o '23/11/26' -> '2026-11-23' (el formato que espera PostgreSQL).
    Si la fecha no existe (el OCR puede leer mal un numero) devuelve None: una fecha invalida
    haria fallar el guardado y se perderia la denuncia."""
    if not valor:
        return None
    dia, mes, anio = valor.split("/")
    if len(anio) == 2:
        anio = "20" + anio
    try:
        return date(int(anio), int(mes), int(dia)).isoformat()
    except ValueError:
        return None


def _buscar_grupo(patron: re.Pattern, texto: str) -> str | None:
    match = patron.search(texto)
    return match.group(1) if match else None
