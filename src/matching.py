"""Reglas para decidir si una persona denunciada ya existe en la base.

Todo acá es código común (sin IA ni base de datos): recibe fichas y devuelve una decisión.
Una "ficha" es un diccionario con las claves: documento, apellido, nombre, domicilio
(cualquiera puede ser None).

Reglas (las que definimos). Solo cuentan dos referencias: el documento y el nombre.
  - Documento idéntico                                   -> misma persona (se une al caso).
  - Documento muy parecido + nombre parecido (las 2 juntas) -> misma persona (se une al caso).
  - Documento muy parecido pero nombre distinto, o nombre
    parecido pero sin documento para comparar            -> posible coincidencia (revisión humana).
  - Nada de lo anterior                                  -> persona distinta.

El domicilio NO decide nada: los formularios no lo traen casi nunca. Si las dos fichas lo tienen,
se calcula su similitud solo para mostrársela a quien revise una posible coincidencia.
"""
import re
import unicodedata
from difflib import SequenceMatcher

# ---- Umbrales (se ajustan con casos de prueba) ----
MAX_DIFERENCIA_DOCUMENTO = 1   # "muy parecido" = difiere en a lo sumo 1 dígito
MIN_DIGITOS_DOCUMENTO = 6      # menos dígitos que esto no se considera un documento
UMBRAL_NOMBRE = 0.90           # similitud mínima (0 a 1) para considerar el nombre parecido

# Abreviaturas habituales en domicilios, para que "Av." y "Avenida" cuenten igual.
_ABREVIATURAS = {
    "av": "avenida", "avda": "avenida", "bv": "boulevard", "bvd": "boulevard",
    "pje": "pasaje", "dpto": "departamento", "depto": "departamento",
    "nro": "", "num": "", "numero": "", "n": "",
}

MISMA_PERSONA = "misma_persona"
POSIBLE_COINCIDENCIA = "posible_coincidencia"
DISTINTO = "distinto"


# ---------------------------------------------------------------- normalización
def normalizar_documento(documento: str | None) -> str | None:
    """'DNI 30.712.708' -> '30712708'. Devuelve None si no hay un documento utilizable."""
    if not documento:
        return None
    digitos = re.sub(r"\D", "", documento)
    return digitos if len(digitos) >= MIN_DIGITOS_DOCUMENTO else None


def _sin_tildes_y_signos(texto: str) -> str:
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    texto = re.sub(r"[^a-z0-9\s]", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def _tokens_nombre(apellido: str | None, nombre: str | None) -> list[str]:
    """Palabras del nombre completo, sin tildes y ordenadas (así 'Pérez, Ana' = 'Ana Perez')."""
    completo = _sin_tildes_y_signos(f"{apellido or ''} {nombre or ''}")
    return sorted(completo.split())


def _normalizar_domicilio(domicilio: str | None) -> str | None:
    if not domicilio:
        return None
    palabras = [_ABREVIATURAS.get(p, p) for p in _sin_tildes_y_signos(domicilio).split()]
    texto = " ".join(p for p in palabras if p)
    return texto or None


# ---------------------------------------------------------------- comparaciones
def _distancia_documento(a: str, b: str) -> int:
    """Cantidad mínima de cambios entre dos documentos: sustituir, borrar o insertar un
    dígito, o intercambiar dos dígitos contiguos, cuenta 1 (errores típicos de tipeo)."""
    filas = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        filas[i][0] = i
    for j in range(len(b) + 1):
        filas[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            costo = 0 if a[i - 1] == b[j - 1] else 1
            filas[i][j] = min(filas[i - 1][j] + 1, filas[i][j - 1] + 1, filas[i - 1][j - 1] + costo)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                filas[i][j] = min(filas[i][j], filas[i - 2][j - 2] + 1)
    return filas[len(a)][len(b)]


def comparar_documentos(doc_a: str | None, doc_b: str | None) -> str:
    """Devuelve 'identico', 'parecido', 'distinto' o 'falta' (si alguno no tiene documento)."""
    a, b = normalizar_documento(doc_a), normalizar_documento(doc_b)
    if a is None or b is None:
        return "falta"
    if a == b:
        return "identico"
    if _distancia_documento(a, b) <= MAX_DIFERENCIA_DOCUMENTO:
        return "parecido"
    return "distinto"


def similitud_nombre(ficha_a: dict, ficha_b: dict) -> float | None:
    """0 a 1. None si a alguna ficha le falta el nombre."""
    ta = _tokens_nombre(ficha_a.get("apellido"), ficha_a.get("nombre"))
    tb = _tokens_nombre(ficha_b.get("apellido"), ficha_b.get("nombre"))
    if not ta or not tb:
        return None
    similitud = SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    # Caso típico: una ficha omite el segundo nombre ("Carla Velázquez" vs "Carla Sthefania Velázquez").
    corto, largo = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if len(corto) >= 2 and set(corto) <= set(largo):
        similitud = max(similitud, 0.92)
    return round(similitud, 3)


def similitud_domicilio(ficha_a: dict, ficha_b: dict) -> float | None:
    """0 a 1. None si a alguna ficha le falta el domicilio."""
    da = _normalizar_domicilio(ficha_a.get("domicilio"))
    db = _normalizar_domicilio(ficha_b.get("domicilio"))
    if not da or not db:
        return None
    return round(SequenceMatcher(None, da, db).ratio(), 3)


def comparar(ficha_a: dict, ficha_b: dict) -> dict:
    """Compara dos fichas y devuelve la decisión con sus motivos.

    {"decision": misma_persona | posible_coincidencia | distinto,
     "documento": identico|parecido|distinto|falta, "nombre": float|None, "domicilio": float|None,
     "puntaje": float (solo para ordenar candidatos), "motivo": texto}
    """
    doc = comparar_documentos(ficha_a.get("documento"), ficha_b.get("documento"))
    # La persona ya guardada puede tener otras formas en que apareció escrito su documento. Coincidir
    # con una de esas variantes cuenta como "parecido" (no como idéntico): además tiene que coincidir
    # el nombre, porque una variante suele ser un error de tipeo y podría ser el DNI de otra persona.
    if doc != "identico" and any(
        comparar_documentos(ficha_a.get("documento"), v) in ("identico", "parecido")
        for v in ficha_b.get("dni_variantes") or []
    ):
        doc = "parecido"
    nombre = similitud_nombre(ficha_a, ficha_b)
    domicilio = similitud_domicilio(ficha_a, ficha_b)   # solo informativo: no interviene en la decisión
    nombre_ok = nombre is not None and nombre >= UMBRAL_NOMBRE

    if doc == "identico":
        decision, motivo = MISMA_PERSONA, "documento idéntico"
    elif doc == "parecido":
        if nombre_ok:
            decision, motivo = MISMA_PERSONA, "documento muy parecido y nombre parecido"
        else:
            decision, motivo = POSIBLE_COINCIDENCIA, (
                "documento muy parecido pero el nombre no es parecido" if nombre is not None
                else "documento muy parecido pero falta el nombre")
    elif doc == "falta":
        if nombre_ok:
            decision, motivo = POSIBLE_COINCIDENCIA, "nombre parecido y falta el documento en alguna de las dos"
        else:
            decision, motivo = DISTINTO, "falta el documento y el nombre no es parecido"
    else:  # documentos claramente distintos
        decision, motivo = DISTINTO, "documento distinto"

    return {
        "decision": decision, "documento": doc, "nombre": nombre, "domicilio": domicilio,
        "puntaje": _puntaje(doc, nombre), "motivo": motivo,
    }


def _puntaje(doc: str, nombre: float | None) -> float:
    """Número de 0 a 1 solo para ordenar candidatos (no decide nada)."""
    partes = []  # (peso, valor)
    if doc != "falta":
        partes.append((0.6, {"identico": 1.0, "parecido": 0.9, "distinto": 0.0}[doc]))
    if nombre is not None:
        partes.append((0.4, nombre))
    if not partes:
        return 0.0
    return round(sum(p * v for p, v in partes) / sum(p for p, _ in partes), 3)


def decidir(ficha_nueva: dict, candidatos: list[dict]) -> dict:
    """Compara la ficha nueva contra una lista de candidatos y decide qué hacer.

    Cada candidato es una ficha con una clave extra "id" (el id del denunciado o del caso).
    Devuelve {"accion": "unir" | "posibles" | "nuevo", "unir_con": id | None, "posibles": [...]}.
      - "unir": hay una única persona que cumple las reglas de unión automática.
      - "posibles": nada se une solo, pero hay candidatos parecidos (o varios que cumplen: ambiguo).
      - "nuevo": nadie se parece.
    """
    resultados = []
    for candidato in candidatos:
        r = comparar(ficha_nueva, candidato)
        r["id"] = candidato.get("id")
        resultados.append(r)
    resultados.sort(key=lambda r: r["puntaje"], reverse=True)

    misma = [r for r in resultados if r["decision"] == MISMA_PERSONA]
    posibles = [r for r in resultados if r["decision"] == POSIBLE_COINCIDENCIA]

    if len(misma) == 1:
        return {"accion": "unir", "unir_con": misma[0]["id"], "posibles": posibles}
    if len(misma) > 1:
        # Dos personas distintas de la base cumplen las reglas: no elegimos nosotros, lo revisa una persona.
        return {"accion": "posibles", "unir_con": None, "posibles": misma + posibles}
    if posibles:
        return {"accion": "posibles", "unir_con": None, "posibles": posibles}
    return {"accion": "nuevo", "unir_con": None, "posibles": []}
