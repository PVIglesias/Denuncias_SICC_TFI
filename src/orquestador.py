import logging
import re
import uuid
from datetime import datetime

from . import config
from .agente import analizar_con_agente
from .duplicados import calcular_huella, descartar_si_repetida
from .extractor_estructurado import extraer_datos_estructurados
from .extractor_ia import analizar_denuncia
from .repositorio_analisis import guardar_analisis
from .repositorio_denuncias import guardar_denuncia
from .validacion import combinar_con_camino1

logger = logging.getLogger(__name__)

# grupo de datos -> (seccion dentro de "datos", campos clave que, si faltan, justifican consultar al modelo)
_GRUPOS_DATOS = {
    "denunciado": ("denunciado", ("nombre", "apellido", "documento")),
    "denunciante": ("denunciante", ("nombre", "apellido", "documento")),
    "expediente": ("denuncia", ("expediente_sac", "expediente_n", "unidad_judicial", "localidad", "fecha_denuncia")),
}


def procesar_denuncia(texto_relato: str, correo: dict, textos_adjuntos: list[str] | None = None) -> int | None:
    """Extrae los datos de una denuncia y la guarda SIEMPRE en la base de datos (salvo que ya esté
    registrada: en ese caso queda en "descartes" y devuelve None, sin gastar consultas a Gemini).
    Camino 1: lee la seccion estructurada (si la trae). Camino 2 (RAG + Gemini): arma el
    reporte de indicadores, completa los datos que el Camino 1 no encontro y se valida
    contra el Camino 1. Si algo queda incompleto, falla o no coincide, la denuncia se
    guarda igual, marcada para revision. Devuelve su id.
    `textos_adjuntos` es el texto de cada adjunto, sin los datos del mail: se usa para detectar repetidos."""
    datos = extraer_datos_estructurados(texto_relato) or _datos_vacios()

    huella = calcular_huella(textos_adjuntos if textos_adjuntos is not None else [texto_relato])
    if descartar_si_repetida(huella, datos["denuncia"].get("expediente_sac"), correo, texto_relato):
        return None

    tiene_datos_personas = datos.get("secciones", {}).get("datos_personas", False)

    if not tiene_datos_personas:
        logger.warning("No se encontro la seccion con los datos de las personas; se guarda igual y se marca para revision.")

    chroma_uid = uuid.uuid4().hex
    analisis = _analizar(chroma_uid, texto_relato, datos)

    _completar_datos(datos, analisis)
    _completar_fecha_hechos(datos, analisis)
    discrepancias = combinar_con_camino1(datos, analisis)
    if discrepancias:
        logger.warning("El modelo y el Camino 1 no coinciden en: %s", discrepancias)

    requiere_revision = (
        not tiene_datos_personas
        or analisis["hubo_errores"]
        or datos["denuncia"].get("fecha_hechos") is None
        or bool(discrepancias)
    )

    denuncia_id = guardar_denuncia(
        datos, texto_relato, correo=correo, requiere_revision=requiere_revision, huella=huella
    )
    logger.info(
        "Denuncia guardada en la base de datos: id=%s, requiere_revision=%s",
        denuncia_id, requiere_revision,
    )

    try:
        guardar_analisis(denuncia_id, chroma_uid, analisis)
    except Exception:
        logger.exception("La denuncia %s quedo guardada, pero fallo el guardado del reporte", denuncia_id)
    return denuncia_id


def _analizar(chroma_uid: str, texto_relato: str, datos: dict) -> dict:
    """Analiza la denuncia con el agente (si está activado) o con el flujo fijo.
    Si el agente falla por completo, se usa el flujo fijo; si este también falla, se devuelve un
    análisis vacío marcado con errores para que la denuncia se guarde igual."""
    grupos = _grupos_a_consultar(datos)
    if config.USAR_AGENTE:
        try:
            analisis = analizar_con_agente(chroma_uid, texto_relato, grupos, datos["denunciado"])
            logger.info("Análisis hecho con el agente (modo: %s)", analisis["modo"])
            return analisis
        except Exception as exc:
            logger.warning("El agente falló por completo (%s); se usa el flujo fijo", exc)
    try:
        return analizar_denuncia(chroma_uid, texto_relato, grupos)
    except Exception as exc:
        logger.warning("No se pudo analizar la denuncia con el modelo: %s", exc)
        return {"indicadores": {}, "resumen": None, "fecha_hechos": None, "datos": {}, "auditoria": [],
                "hubo_errores": True}


def _datos_vacios() -> dict:
    return {"denunciado": {}, "denunciante": {}, "grupo_familiar": {}, "indicadores": {}, "denuncia": {}}


def _grupos_a_consultar(datos: dict) -> list[str]:
    return [
        grupo
        for grupo, (seccion, campos) in _GRUPOS_DATOS.items()
        if any(datos[seccion].get(campo) is None for campo in campos)
    ]


def _completar_datos(datos: dict, analisis: dict) -> None:
    """Agrega los datos que encontro el modelo, sin pisar nunca lo que leyo el Camino 1."""
    for grupo, (seccion, _) in _GRUPOS_DATOS.items():
        for campo, valor in analisis["datos"].get(grupo, {}).items():
            if datos[seccion].get(campo) is not None:
                continue
            convertido = _convertir(campo, valor)
            if convertido is not None:
                datos[seccion][campo] = convertido


def _convertir(campo: str, valor: str):
    if campo == "edad":
        numero = re.search(r"\d+", valor)
        return int(numero.group()) if numero else None
    if campo == "fecha_denuncia":
        return _fecha_iso(valor)
    return valor


def _fecha_iso(valor: str) -> str | None:
    try:
        return datetime.strptime(valor.strip(), "%d/%m/%Y").date().isoformat()
    except ValueError:
        logger.warning("El modelo devolvio una fecha con formato inesperado: %r", valor)
        return None


def _completar_fecha_hechos(datos: dict, analisis: dict) -> None:
    if datos["denuncia"].get("fecha_hechos"):
        return
    valor = analisis.get("fecha_hechos")
    if not valor:
        return
    fecha = _fecha_iso(valor)
    if fecha:
        datos["denuncia"]["fecha_hechos"] = fecha
