import re

_RE_MARCADOR_PAGINA = re.compile(r"--- Página (\d+) ---\n")
_RE_FIN_DE_ORACION = re.compile(r"(?<=[.!?])\s+")
_TAMANO_BLOQUE = 3000  # caracteres, aproximadamente una pagina de texto


def fragmentar_por_pagina(texto: str) -> list[dict]:
    """Corta el texto en fragmentos. Cada fragmento es un dict con:
    - pagina: numero de pagina real (solo PDF), o None
    - bloque: numero correlativo del fragmento, empezando en 1
    - texto: el contenido

    Si el texto trae marcadores de pagina (PDF), corta por pagina.
    Si no (por ejemplo un .docx, que no tiene paginas reales), corta en
    bloques de tamano parecido a una pagina, respetando parrafos y oraciones."""
    partes = _RE_MARCADOR_PAGINA.split(texto)

    if len(partes) == 1:
        fragmentos = [
            {"pagina": None, "texto": bloque} for bloque in _cortar_por_tamano(texto)
        ]
    else:
        fragmentos = []
        texto_previo = partes[0].strip()
        if texto_previo:
            fragmentos.append({"pagina": None, "texto": texto_previo})
        for i in range(1, len(partes), 2):
            contenido = partes[i + 1].strip()
            if contenido:
                fragmentos.append({"pagina": int(partes[i]), "texto": contenido})

    for numero, fragmento in enumerate(fragmentos, start=1):
        fragmento["bloque"] = numero
    return fragmentos


def _cortar_por_tamano(texto: str) -> list[str]:
    unidades = []
    for parrafo in texto.split("\n"):
        parrafo = parrafo.strip()
        if parrafo:
            unidades.extend(_partir_si_es_largo(parrafo))

    bloques = []
    actual = ""
    for unidad in unidades:
        if actual and len(actual) + len(unidad) + 1 > _TAMANO_BLOQUE:
            bloques.append(actual)
            actual = unidad
        else:
            actual = f"{actual}\n{unidad}" if actual else unidad
    if actual:
        bloques.append(actual)
    return bloques


def _partir_si_es_largo(parrafo: str) -> list[str]:
    if len(parrafo) <= _TAMANO_BLOQUE:
        return [parrafo]
    partes = []
    for oracion in _RE_FIN_DE_ORACION.split(parrafo):
        while len(oracion) > _TAMANO_BLOQUE:
            partes.append(oracion[:_TAMANO_BLOQUE])
            oracion = oracion[_TAMANO_BLOQUE:]
        partes.append(oracion)
    return partes
