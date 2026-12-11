"""Pesos del perfil de riesgo. Son los del grupo (generador/catalogos.py de la maqueta),
versión "pesos-v0.1 (propuesta validada 28/11/2026)". Para cambiar el puntaje se edita solo acá.
"""

VERSION = "pesos-v0.1 (propuesta validada 28/11/2026)"

# Indicadores de la denuncia: peso. Los dos de "arma" forman un solo grupo: cuenta el mayor.
INDICADORES = {
    "arma_mencionada": 6, "arma_en_hecho": 7, "viol_sexual": 6, "viol_fisica": 4, "viol_psicologica": 2,
    "viol_economica": 1, "lesiones_previas": 3, "golpes_previos": 3, "gravedad_inmediato": 3,
    "denuncias_previas": 2, "salud_mental": 2, "consumo": 2, "boton_previo": 2, "hijos_comun": 1,
    "estrangulamiento": 8, "amenaza_muerte": 6, "incumplimiento_relatado": 5, "embarazo": 4,
    "amenaza_suicidio": 4, "nnya_presentes": 3, "separacion_reciente": 3, "escalada": 3, "celos_control": 2,
}
GRUPOS_DE_PESO = {"arma_mencionada": "arma", "arma_en_hecho": "arma"}

# Operaciones del SAC: (peso, cómo vence, categoría)
#   "si" = tiene fecha de vencimiento · "evento" = no vence · "hasta_cancelacion" = rige hasta que otra la cancela
OPERACIONES = {
    "RESTRICCION": (4, "si", "medidas"), "PRORROGA": (1, "evento", "medidas"), "EXCLUSION": (4, "si", "medidas"),
    "BOTON": (3, "si", "medidas"), "DUAL": (6, "si", "medidas"), "INCUMPLIMIENTO": (7, "evento", "medidas"),
    "CESE_MEDIDAS": (0, "evento", "medidas"), "IMPUTACION": (3, "evento", "penal"),
    "PREVENTIVA": (6, "hasta_cancelacion", "penal"), "LIBERTAD": (3, "evento", "penal"),
    "CONDENA": (6, "evento", "penal"), "INTERNACION": (4, "hasta_cancelacion", "salud"),
    "ALTA": (1, "evento", "salud"), "SENAF": (4, "si", "ninez"), "SUSP_REGIMEN": (3, "si", "ninez"),
}

# Categorías: (nombre, tope). La suma de los topes es 100.
CATEGORIAS = {
    "denuncias": ("Denuncias y recurrencia", 35),
    "medidas": ("Medidas y cumplimiento", 25),
    "penal": ("Situación penal", 20),
    "salud": ("Salud mental", 10),
    "ninez": ("Niñez y familia", 10),
}

# Lo viejo pesa menos: (hasta cuántos días, factor). Lo vigente siempre cuenta entero.
FACTOR_TEMPORAL = [(90, 1.0), (365, 0.6), (365 * 3, 0.3), (365 * 10, 0.1)]
DIAS_MAXIMOS_OPERACION = 3650

RECURRENCIA_POR_DENUNCIA = 1     # por cada denuncia adicional en los últimos 12 meses
RECURRENCIA_MAXIMO = 5

FRANJAS = [(0, "Bajo"), (15, "Moderado"), (35, "Alto"), (60, "Muy alto")]
