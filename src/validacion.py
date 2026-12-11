"""Combina lo que marca el formulario (Camino 1) con lo que encontró el modelo.

Un indicador está presente si lo marca el formulario O si el modelo lo encontró con una cita
comprobada en el texto. Los desacuerdos que mandan a revisión son los de la maqueta del grupo:
armas (el modelo encuentra una y el formulario dice "No") e hijos en común.
"""
import unicodedata

from .indicadores import codigos

_CLASES_VIOLENCIA = {
    "viol_fisica": "fisic", "viol_psicologica": "psicolog", "viol_economica": "econom", "viol_sexual": "sexual",
}
_DEL_FORMULARIO = {
    "arma_mencionada": "armas_mencionadas", "golpes_previos": "golpes_hechos_anteriores",
    "lesiones_previas": "lesiones_previas", "denuncias_previas": "denuncias_previas",
    "salud_mental": "salud_mental", "consumo": "consumo_sustancias",
}


def explicitos_formulario(datos: dict) -> dict[str, bool | None]:
    """{código: True/False} de lo que se lee del formulario. Lo que no figura no aparece."""
    formulario = datos.get("indicadores") or {}
    valores = {codigo: formulario.get(campo) for codigo, campo in _DEL_FORMULARIO.items()}
    if formulario.get("boton_antipanico") is not None:
        valores["boton_previo"] = not formulario["boton_antipanico"].strip().lower().startswith("nunca")
    if formulario.get("clase_violencia"):
        clases = [_sin_tildes(c) for c in formulario["clase_violencia"]]
        for codigo, raiz in _CLASES_VIOLENCIA.items():
            valores[codigo] = any(raiz in clase for clase in clases)
    if formulario.get("gravedad") is not None:
        valores["gravedad_inmediato"] = formulario["gravedad"].strip().upper() == "INMEDIATO"
    valores["hijos_comun"] = (datos.get("grupo_familiar") or {}).get("hijos_en_comun")
    return {codigo: valor for codigo, valor in valores.items() if valor is not None}


def combinar_con_camino1(datos: dict, analisis: dict) -> list[str]:
    """Deja en analisis["indicadores"] los 23 indicadores con su resultado final (aunque Gemini haya
    fallado, lo del formulario queda). Devuelve los desacuerdos que mandan la denuncia a revisión."""
    formulario = explicitos_formulario(datos)
    del_modelo = analisis.get("indicadores") or {}
    modelo = {c: (del_modelo.get(c) or {}).get("presente") for c in codigos()}

    discrepancias = []
    if formulario.get("arma_mencionada") is False and (modelo["arma_mencionada"] or modelo["arma_en_hecho"]):
        discrepancias.append("armas")
    hijos = formulario.get("hijos_comun")
    if hijos is not None and modelo["hijos_comun"] is not None and hijos != modelo["hijos_comun"]:
        discrepancias.append("hijos_comun")

    finales = {}
    for codigo in codigos():
        resultado = dict(del_modelo.get(codigo) or {"cantidad": None, "valor": None, "menciones": []})
        en_formulario = formulario.get(codigo)
        if en_formulario or modelo[codigo]:
            resultado["presente"] = True
        elif en_formulario is False or modelo[codigo] is False:
            resultado["presente"] = False
        else:
            resultado["presente"] = None   # no hay forma de saberlo
        resultado["camino1_presente"] = en_formulario
        resultado["coincide"] = None
        finales[codigo] = resultado

    if "arma_mencionada" in formulario:
        finales["arma_mencionada"]["coincide"] = "armas" not in discrepancias
    if hijos is not None and modelo["hijos_comun"] is not None:
        finales["hijos_comun"]["coincide"] = "hijos_comun" not in discrepancias

    analisis["indicadores"] = finales
    return discrepancias


def _sin_tildes(texto: str) -> str:
    return unicodedata.normalize("NFD", texto.lower()).encode("ascii", "ignore").decode()
