"""Herramientas (tools de LangChain) que usa el agente.

Son envoltorios finos de cosas que ya existen:
  - analizar_grupo               -> RAG #1 (fragmentos de la denuncia) + Gemini, un grupo de indicadores
  - resumir_denuncia             -> RAG #1 + Gemini: resumen para la ficha y fecha de los hechos
  - extraer_datos                -> RAG #1 + Gemini para personas y expediente
  - buscar_denunciados_similares -> RAG #2 (fichas de personas) + reglas de matching

Cada denuncia tiene sus propias herramientas (crear_herramientas) porque están "atadas" a su
chroma_uid: el modelo no tiene que pasarlo ni puede equivocarse de denuncia. Además, todo lo que
las herramientas obtienen se guarda en `registro`, con el mismo formato que devuelve
extractor_ia.analizar_denuncia(), para guardarlo en la base y auditarlo.
"""
import json
from typing import Literal

from langchain_core.tools import tool

from . import extractor_ia
from .indicadores import nombres_grupos
from .personas_store import evaluar_persona

_GrupoIndicadores = Literal[tuple(nombres_grupos())]
_GrupoDatos = Literal[tuple(extractor_ia.nombres_grupos_datos())]


def crear_herramientas(chroma_uid: str) -> tuple[list, dict]:
    """Devuelve (lista de herramientas, registro). La denuncia ya tiene que estar indexada
    (extractor_ia.indexar_denuncia). El registro se va llenando a medida que el agente las usa."""
    registro = {"indicadores": {}, "resumen": None, "fecha_hechos": None, "datos": {},
                "auditoria": [], "coincidencia": None}

    @tool
    def analizar_grupo(grupo: _GrupoIndicadores) -> str:
        """Busca en la denuncia un GRUPO de indicadores de gravedad: 'violencia' (tipos de violencia,
        control, escalada), 'armas_peligro' (armas, amenazas, estrangulamiento), 'antecedentes'
        (hechos y denuncias previas, incumplimientos) o 'contexto' (salud, consumo, hijos, embarazo).
        Devuelve los indicadores presentes."""
        resultados, entrada = extractor_ia.analizar_un_grupo(chroma_uid, grupo)
        registro["indicadores"].update(resultados)
        registro["auditoria"].append(entrada)
        if entrada["error"]:
            return json.dumps({"grupo": grupo, "error": "la consulta falló, se puede reintentar"}, ensure_ascii=False)
        return json.dumps({"grupo": grupo, "presentes": [c for c, r in resultados.items() if r["presente"]]},
                          ensure_ascii=False)

    @tool
    def resumir_denuncia() -> str:
        """Escribe el resumen de la denuncia para la ficha y obtiene la fecha de los hechos."""
        resultado, entrada = extractor_ia.resumir(chroma_uid)
        registro["auditoria"].append(entrada)
        if resultado is None:
            return json.dumps({"error": "la consulta falló, se puede reintentar"}, ensure_ascii=False)
        registro["resumen"] = resultado["resumen"]
        registro["fecha_hechos"] = resultado["fecha_hechos"]
        return json.dumps(resultado, ensure_ascii=False)

    @tool
    def extraer_datos(grupo: _GrupoDatos) -> str:
        """Extrae de la denuncia los datos de un grupo: 'denunciado' (la persona acusada),
        'denunciante' (quien denuncia) o 'expediente' (número, unidad judicial, localidad, fecha)."""
        campos, entrada = extractor_ia.analizar_un_grupo_datos(chroma_uid, grupo)
        registro["auditoria"].append(entrada)
        if campos is None:
            return json.dumps({"grupo": grupo, "error": "la consulta falló, se puede reintentar"}, ensure_ascii=False)
        registro["datos"][grupo] = campos
        return json.dumps({"grupo": grupo, "campos": campos}, ensure_ascii=False)

    @tool
    def buscar_denunciados_similares(documento: str = "", apellido: str = "", nombre: str = "", domicilio: str = "") -> str:
        """Busca entre las personas ya guardadas a quién se parece el denunciado de esta denuncia.
        Pasá los datos que tengas (los que no, vacíos). Devuelve la decisión: 'unir' (misma persona),
        'posibles' (parecidos que revisa una persona) o 'nuevo' (no se parece a nadie)."""
        ficha = {"documento": documento or None, "apellido": apellido or None,
                 "nombre": nombre or None, "domicilio": domicilio or None}
        decision = evaluar_persona(ficha)
        registro["coincidencia"] = decision
        return json.dumps({
            "accion": decision["accion"],
            "unir_con": decision["unir_con"],
            "posibles": [{"id": p["id"], "motivo": p["motivo"], "puntaje": p["puntaje"]} for p in decision["posibles"]],
        }, ensure_ascii=False)

    return [analizar_grupo, resumir_denuncia, extraer_datos, buscar_denunciados_similares], registro
