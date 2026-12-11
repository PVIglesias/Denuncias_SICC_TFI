"""Agente de LangChain que analiza una denuncia usando herramientas.

Reemplaza al flujo fijo de extractor_ia.analizar_denuncia(): en lugar de que el código consulte
siempre lo mismo en el mismo orden, un modelo (Gemini) decide qué herramientas llamar y en qué orden
(src/herramientas.py). El agente NO ve el texto de la denuncia: solo ve lo que devuelven las
herramientas, que a su vez buscan los fragmentos relevantes con RAG.

Garantías (la denuncia nunca se pierde):
  - Límites: como máximo _MAX_TURNOS turnos del modelo y _MAX_HERRAMIENTAS llamadas a herramientas.
  - Respaldo: lo que el agente no haya podido resolver (porque se rindió, falló o llegó al tope)
    lo completa el flujo fijo de siempre, consulta por consulta.
  - Devuelve el mismo formato que analizar_denuncia(), más "coincidencia" y "modo".
"""
import json
import logging

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain_core.messages import AIMessage, HumanMessage

from . import config, extractor_ia
from .herramientas import crear_herramientas
from .indicadores import GRUPOS, nombres_grupos

logger = logging.getLogger(__name__)

_MAX_TURNOS = 6          # veces que el agente puede "pensar" (llamar al modelo) por denuncia
_MAX_HERRAMIENTAS = 11   # llamadas a herramientas por denuncia (4 grupos + resumen + 3 datos + 1 búsqueda + margen)

_SISTEMA = (
    "Sos un agente que analiza una denuncia de violencia familiar usando herramientas. "
    "No tenés el texto de la denuncia: toda la información sale de las herramientas.\n"
    "1. Llamá a analizar_grupo una vez por cada grupo (violencia, armas_peligro, antecedentes, "
    "contexto) y a resumir_denuncia una vez. Llamá a extraer_datos SOLO para los grupos que el "
    "pedido indique como faltantes, una vez por grupo; si dice 'ninguno', no la uses. "
    "Pedí todo junto, en el mismo turno.\n"
    "2. Cuando conozcas algún dato del denunciado (documento, apellido o nombre), llamá una sola "
    "vez a buscar_denunciados_similares con lo que tengas. Si los datos del denunciado faltan, "
    "primero obtenelos con extraer_datos('denunciado').\n"
    "3. Si una herramienta devuelve error, reintentá esa consulta una sola vez. No repitas las "
    "consultas que salieron bien.\n"
    "4. No inventes datos. Terminá con un resumen de una o dos frases de lo que encontraste."
)


def analizar_con_agente(chroma_uid: str, texto_relato: str, grupos_datos: list[str],
                        denunciado_conocido: dict | None = None, modelo=None) -> dict:
    """Analiza la denuncia con el agente y completa con el flujo fijo lo que haya quedado sin resolver.
    `grupos_datos` son los grupos que el Camino 1 no encontró; `denunciado_conocido` son los datos del
    denunciado que el Camino 1 sí leyó. Nunca lanza error por una consulta o por el agente."""
    extractor_ia.indexar_denuncia(chroma_uid, texto_relato)
    herramientas, registro = crear_herramientas(chroma_uid)
    pedido = _pedido(grupos_datos, denunciado_conocido)
    traza = {"turnos": 0, "llamadas": [], "mensaje_final": None, "tope_alcanzado": False}
    error_agente = None

    try:
        agente = create_agent(
            model=modelo or extractor_ia.obtener_modelo(),
            tools=herramientas,
            system_prompt=_SISTEMA,
            middleware=[
                ModelCallLimitMiddleware(run_limit=_MAX_TURNOS, exit_behavior="end"),
                ToolCallLimitMiddleware(run_limit=_MAX_HERRAMIENTAS, exit_behavior="continue"),
            ],
        )
        resultado = agente.invoke({"messages": [HumanMessage(pedido)]})
        _leer_traza(resultado["messages"], traza)
    except Exception as exc:
        error_agente = str(exc)[:500]
        logger.warning("El agente falló (%s); se completa con el flujo fijo", error_agente)

    respaldo = _completar_con_flujo_fijo(chroma_uid, registro, grupos_datos)
    if respaldo:
        logger.info("El flujo fijo completó lo que el agente no resolvió: %s", respaldo)

    hubo_errores = (
        any(not _grupo_resuelto(registro, g) for g in nombres_grupos())
        or registro["resumen"] is None
        or any(g not in registro["datos"] for g in grupos_datos)
    )
    auditoria = registro["auditoria"] + [{
        "indicador": "agente",
        "modelo": config.GEMINI_MODEL,
        "prompt": f"{_SISTEMA}\n\n{pedido}",
        "fragmentos": [],
        "respuesta": {**traza, "respaldo": respaldo, "coincidencia": registro["coincidencia"]},
        "error": error_agente,
    }]
    return {
        "indicadores": registro["indicadores"],
        "resumen": registro["resumen"],
        "fecha_hechos": registro["fecha_hechos"],
        "datos": registro["datos"],
        "auditoria": auditoria,
        "hubo_errores": hubo_errores,
        "coincidencia": registro["coincidencia"],
        "modo": "agente+respaldo" if respaldo else "agente",
    }


def _pedido(grupos_datos: list[str], denunciado_conocido: dict | None) -> str:
    conocido = {k: v for k, v in (denunciado_conocido or {}).items()
                if v is not None and k in ("documento", "apellido", "nombre", "domicilio")}
    if conocido:
        denunciado = f"Datos del denunciado ya leídos del formulario: {json.dumps(conocido, ensure_ascii=False)}."
    else:
        denunciado = "Todavía no hay datos del denunciado."
    faltan = ", ".join(grupos_datos) if grupos_datos else "ninguno"
    return f"Analizá la denuncia.\n{denunciado}\nGrupos de datos que faltan y hay que extraer: {faltan}."


def _leer_traza(mensajes: list, traza: dict) -> None:
    """Resume lo que hizo el agente: turnos, herramientas llamadas, mensaje final y si llegó al tope."""
    ultimo_ai = None
    for mensaje in mensajes:
        if not isinstance(mensaje, AIMessage):
            continue
        ultimo_ai = mensaje
        if mensaje.usage_metadata:   # los mensajes que genera el modelo traen consumo; el aviso de tope no
            traza["turnos"] += 1
        for llamada in mensaje.tool_calls:
            traza["llamadas"].append({"herramienta": llamada["name"], "argumentos": llamada["args"]})
    if ultimo_ai is not None:
        termino_bien = bool(ultimo_ai.usage_metadata) and not ultimo_ai.tool_calls
        traza["tope_alcanzado"] = not termino_bien
        traza["mensaje_final"] = ultimo_ai.text[:500] if termino_bien else None


def _grupo_resuelto(registro: dict, grupo: str) -> bool:
    return all((registro["indicadores"].get(codigo) or {}).get("presente") is not None for codigo in GRUPOS[grupo])


def _completar_con_flujo_fijo(chroma_uid: str, registro: dict, grupos_datos: list[str]) -> list[str]:
    """Consulta, con el flujo fijo de siempre, todo lo que el agente no resolvió.
    Devuelve los nombres de las consultas que hizo."""
    hechas = []
    for grupo in nombres_grupos():
        if not _grupo_resuelto(registro, grupo):
            resultados, entrada = extractor_ia.analizar_un_grupo(chroma_uid, grupo)
            registro["indicadores"].update(resultados)
            registro["auditoria"].append(entrada)
            hechas.append(grupo)
    if registro["resumen"] is None:
        resultado, entrada = extractor_ia.resumir(chroma_uid)
        if resultado is not None:
            registro["resumen"], registro["fecha_hechos"] = resultado["resumen"], resultado["fecha_hechos"]
        registro["auditoria"].append(entrada)
        hechas.append("resumen")
    for grupo in grupos_datos:
        if grupo not in registro["datos"]:
            campos, entrada = extractor_ia.analizar_un_grupo_datos(chroma_uid, grupo)
            if campos is not None:
                registro["datos"][grupo] = campos
            registro["auditoria"].append(entrada)
            hechas.append(f"datos_{grupo}")
    return hechas
