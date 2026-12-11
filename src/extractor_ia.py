from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from . import config
from .chroma_store import buscar_fragmentos, guardar_fragmentos
from .fragmentador import fragmentar_por_pagina
from .indicadores import GRUPOS, nombres_grupos

_K_FRAGMENTOS = 6

_SISTEMA_INDICADORES = (
    "Sos un extractor de información de denuncias judiciales de violencia familiar. Te doy una "
    "lista de indicadores y fragmentos de una denuncia. Para cada indicador de la lista que los "
    "fragmentos demuestren, devolvé su código y en 'cita' una frase LITERAL del fragmento que lo "
    "demuestre (máximo 200 caracteres). Podés reconocerlo aunque no use las mismas palabras (por "
    "ejemplo, 'me agarró del cuello' es estrangulamiento), pero solo si la frase lo muestra: no "
    "supongas lo que el texto no dice. Ignorá las negaciones y las ausencias (por ejemplo 'No', "
    "'ninguno', 'no hubo', 'nunca tuvo'), aunque nombren el tema. Si un indicador no está, no lo "
    "incluyas."
)

_SISTEMA_RESUMEN = (
    "Sos un asistente que resume denuncias judiciales de violencia familiar para una ficha. En "
    "'resumen' escribí UNA sola frase de no más de 30 palabras, en español claro, que cuente qué "
    "pasó. Contá solo hechos que figuren en los fragmentos, sin nombres propios. No opines, no "
    "digas si es grave ni califiques el riesgo, y no uses calificaciones legales que el texto no "
    "use (como 'femicidio'). En 'fecha_hechos' poné la fecha en que ocurrieron los "
    "hechos denunciados (no la fecha en que se hizo la denuncia) como DD/MM/AAAA; si no figura, "
    "dejala vacía."
)
_CONSULTA_RESUMEN = "relato de los hechos denunciados: qué pasó, cuándo ocurrió, amenazas y agresiones"

_SISTEMA_DATOS = (
    "Sos un extractor de información de denuncias judiciales de violencia familiar. "
    "Completá solo los campos que figuren de forma explícita en los fragmentos; no inventes "
    "ni deduzcas datos, y dejá vacío lo que no aparezca. El denunciado es la persona acusada; "
    "el denunciante es quien hace la denuncia (puede ser también la víctima). Copiá los "
    "documentos tal como aparecen (por ejemplo 'DNI 12345678') y las fechas como DD/MM/AAAA."
)

_PEDIDO = "A buscar: {descripcion}\n\nFragmentos de la denuncia:\n\n{fragmentos}"


class _Hallazgo(BaseModel):
    codigo: str = Field(description="Código del indicador, exactamente como figura en la lista")
    cita: str = Field(description="Frase copiada literalmente del fragmento, máximo 200 caracteres")


class _ResultadoGrupo(BaseModel):
    hallazgos: list[_Hallazgo] = Field(default_factory=list, description="Una entrada por indicador y cita")


class _Resumen(BaseModel):
    resumen: str = Field(default="", description="Una o dos frases sobre de qué trata la denuncia")
    fecha_hechos: str = Field(default="", description="Fecha de los hechos DD/MM/AAAA, o vacío")


class _Persona(BaseModel):
    nombre: str = Field(default="", description="Nombre de pila")
    apellido: str = Field(default="", description="Apellido")
    documento: str = Field(default="", description="Documento tal como figura, por ejemplo 'DNI 12345678'")
    edad: str = Field(default="", description="Edad en años")
    telefono: str = ""
    domicilio: str = ""


class _Denunciante(_Persona):
    rol: str = Field(default="", description="Por ejemplo: DENUNCIANTE Y VÍCTIMA")
    vinculo_con_denunciado: str = Field(default="", description="Relación con el denunciado, por ejemplo 'pareja actual'")


class _Expediente(BaseModel):
    expediente_sac: str = ""
    expediente_n: str = ""
    unidad_judicial: str = Field(default="", description="Por ejemplo: UNIDAD JUDICIAL 20 - DIR. GRAL. POL. JUD.")
    localidad: str = Field(default="", description="Ciudad donde se hizo la denuncia")
    fecha_denuncia: str = Field(default="", description="Fecha en que se hizo la denuncia, DD/MM/AAAA")


_GRUPOS_DATOS = {
    "denunciado": (
        "datos personales del denunciado, la persona acusada: nombre, apellido, documento, edad, teléfono y domicilio",
        _Persona,
    ),
    "denunciante": (
        "datos personales del denunciante o víctima: nombre, apellido, documento, edad, teléfono, domicilio, rol y vínculo con el denunciado",
        _Denunciante,
    ),
    "expediente": (
        "número de expediente, unidad judicial, ciudad o localidad y fecha en que se hizo la denuncia",
        _Expediente,
    ),
}

_modelo = ChatGoogleGenerativeAI(
    model=config.GEMINI_MODEL,
    google_api_key=config.GEMINI_API_KEY,
    temperature=0,
    max_retries=2,
    timeout=60,
)


def _plantilla(sistema: str) -> ChatPromptTemplate:
    return ChatPromptTemplate.from_messages([("system", sistema), ("human", _PEDIDO)])


# Cada cadena es: plantilla de prompt | modelo con salida estructurada
_plantilla_indicadores = _plantilla(_SISTEMA_INDICADORES)
_plantilla_datos = _plantilla(_SISTEMA_DATOS)
_plantilla_resumen = _plantilla(_SISTEMA_RESUMEN)
_cadena_indicadores = _plantilla_indicadores | _modelo.with_structured_output(_ResultadoGrupo)
_cadena_resumen = _plantilla_resumen | _modelo.with_structured_output(_Resumen)
_cadenas_datos = {
    grupo: _plantilla_datos | _modelo.with_structured_output(esquema)
    for grupo, (_, esquema) in _GRUPOS_DATOS.items()
}


def analizar_denuncia(chroma_uid: str, texto_relato: str, grupos_datos: list[str]) -> dict:
    """Flujo fijo: indexa los fragmentos en Chroma y hace una consulta por cada grupo de
    indicadores y otra para el resumen, mandando a Gemini solo los fragmentos mas parecidos
    (RAG). Ademas consulta los datos de los grupos pedidos (los que el Camino 1 no
    encontro). Nunca lanza error por una consulta: lo registra en la auditoria."""
    indexar_denuncia(chroma_uid, texto_relato)

    indicadores = {}
    datos = {}
    auditoria = []

    for grupo in nombres_grupos():
        resultados, entrada = analizar_un_grupo(chroma_uid, grupo)
        indicadores.update(resultados)
        auditoria.append(entrada)

    resumen, entrada = resumir(chroma_uid)
    auditoria.append(entrada)

    for grupo in grupos_datos:
        campos, entrada = analizar_un_grupo_datos(chroma_uid, grupo)
        if campos is not None:
            datos[grupo] = campos
        auditoria.append(entrada)

    return {
        "indicadores": indicadores,
        "resumen": resumen["resumen"] if resumen else None,
        "fecha_hechos": resumen["fecha_hechos"] if resumen else None,
        "datos": datos,
        "auditoria": auditoria,
        "hubo_errores": any(a["error"] for a in auditoria),
    }


def indexar_denuncia(chroma_uid: str, texto_relato: str) -> None:
    """Corta el texto de la denuncia y guarda sus fragmentos en Chroma (hay que hacerlo antes de consultar)."""
    guardar_fragmentos(chroma_uid, fragmentar_por_pagina(texto_relato))


def analizar_un_grupo(chroma_uid: str, grupo: str) -> tuple[dict, dict]:
    """Consulta UN grupo de indicadores ('violencia', 'armas_peligro', ...) sobre una denuncia ya
    indexada. Devuelve ({codigo: resultado} para todos los del grupo, entrada de auditoria).
    Si la consulta falla, cada resultado queda con presente = None. Nunca lanza error."""
    indicadores = GRUPOS[grupo]
    lista = "indicadores:\n" + "\n".join(f"- {codigo}: {texto}" for codigo, texto in indicadores.items())
    respuesta, fragmentos, entrada = _consultar(
        grupo, lista, _plantilla_indicadores, _cadena_indicadores, chroma_uid,
        consulta="; ".join(indicadores.values()),
    )
    if respuesta is None:
        return {codigo: _resultado_vacio() for codigo in indicadores}, entrada
    return {
        codigo: _armar_resultado([h.cita for h in respuesta.hallazgos if h.codigo.strip() == codigo], fragmentos)
        for codigo in indicadores
    }, entrada


def resumir(chroma_uid: str) -> tuple[dict | None, dict]:
    """Pide el resumen de la ficha y la fecha de los hechos.
    Devuelve ({"resumen", "fecha_hechos"} o None si falló o vino vacío, entrada de auditoria)."""
    respuesta, _, entrada = _consultar(
        "resumen", "resumen de la denuncia y fecha de los hechos", _plantilla_resumen, _cadena_resumen,
        chroma_uid, consulta=_CONSULTA_RESUMEN,
    )
    if respuesta is None or not respuesta.resumen.strip():
        return None, entrada
    return {"resumen": respuesta.resumen.strip(), "fecha_hechos": respuesta.fecha_hechos.strip() or None}, entrada


def analizar_un_grupo_datos(chroma_uid: str, grupo: str) -> tuple[dict | None, dict]:
    """Consulta UN grupo de datos ('denunciado', 'denunciante' o 'expediente').
    Devuelve (campos encontrados o None si la consulta falló, entrada de auditoria)."""
    descripcion, _ = _GRUPOS_DATOS[grupo]
    respuesta, _, entrada = _consultar(
        f"datos_{grupo}", descripcion, _plantilla_datos, _cadenas_datos[grupo], chroma_uid
    )
    if respuesta is None:
        return None, entrada
    return {campo: valor.strip() for campo, valor in respuesta.model_dump().items() if valor.strip()}, entrada


def obtener_modelo():
    """El mismo modelo de Gemini que usan las cadenas (lo usa también el agente)."""
    return _modelo


def nombres_grupos_datos() -> list[str]:
    return list(_GRUPOS_DATOS)


def _consultar(nombre: str, descripcion: str, plantilla: ChatPromptTemplate, cadena, chroma_uid: str,
               consulta: str | None = None):
    """Recupera los fragmentos relevantes (buscando `consulta`, o la descripcion), ejecuta la
    cadena y devuelve (respuesta o None, fragmentos, entrada de auditoria)."""
    fragmentos = _recuperar(chroma_uid, consulta or descripcion)
    variables = {
        "descripcion": descripcion,
        "fragmentos": "\n\n".join(f"[{f['ubicacion']}]\n{f['texto']}" for f in fragmentos),
    }
    entrada = {
        "indicador": nombre,
        "modelo": config.GEMINI_MODEL,
        "prompt": plantilla.invoke(variables).to_string(),
        "fragmentos": [{"ubicacion": f["ubicacion"], "distancia": f["distancia"]} for f in fragmentos],
        "respuesta": None,
        "error": None,
    }
    respuesta = None
    if not fragmentos:
        entrada["error"] = "No hay fragmentos para analizar"
    else:
        try:
            respuesta = cadena.invoke(variables)
            entrada["respuesta"] = respuesta.model_dump()
        except Exception as exc:
            entrada["error"] = str(exc)[:500]
    return respuesta, fragmentos, entrada


def _recuperar(chroma_uid: str, descripcion: str) -> list[dict]:
    fragmentos = buscar_fragmentos(chroma_uid, descripcion, k=_K_FRAGMENTOS)
    for fragmento in fragmentos:
        fragmento["ubicacion"] = (
            f"página {fragmento['pagina']}" if fragmento["pagina"] else f"bloque {fragmento['bloque']}"
        )
    return sorted(fragmentos, key=lambda f: f["bloque"])


def _armar_resultado(citas: list[str], fragmentos: list[dict]) -> dict:
    """Un indicador está presente solo si al menos una de sus citas existe de verdad en el texto."""
    menciones = []
    vistas = set()
    for cita in citas:
        cita = cita.strip()
        clave = _normalizar(cita)
        if not clave or clave in vistas:
            continue
        vistas.add(clave)
        # La ubicacion la calculamos nosotros buscando la cita en los fragmentos,
        # en lugar de confiar en lo que diga el modelo.
        ubicacion = next((f["ubicacion"] for f in fragmentos if clave in _normalizar(f["texto"])), None)
        menciones.append({"cita": cita, "ubicacion": ubicacion, "cita_verificada": ubicacion is not None})

    verificadas = sum(m["cita_verificada"] for m in menciones)
    return {
        "presente": verificadas > 0,
        "cantidad": verificadas,
        "valor": None,
        "menciones": menciones,
    }


def _resultado_vacio() -> dict:
    return {"presente": None, "cantidad": None, "valor": None, "menciones": []}


def _normalizar(texto: str) -> str:
    return " ".join(texto.split()).lower()
