"""Los 23 indicadores de la denuncia (catálogo del grupo), repartidos en 4 grupos.

Cada grupo es UNA consulta a Gemini. La descripción de cada indicador se escribe en el prompt y
también sirve para que el RAG busque los fragmentos relevantes.
"""

GRUPOS = {
    "violencia": {
        "viol_fisica": "violencia física: golpes, empujones, patadas, tirones",
        "viol_psicologica": "violencia psicológica: insultos, humillaciones, amenazas, hostigamiento",
        "viol_economica": "violencia económica: controlar, quitar o retener dinero o bienes",
        "viol_sexual": "violencia sexual: abuso, acoso o agresión sexual",
        "celos_control": "celos, control o acoso: revisar el celular, seguir, vigilar, prohibir salidas",
        "escalada": "escalada: la violencia es cada vez más frecuente o más grave",
    },
    "armas_peligro": {
        "arma_mencionada": "se menciona un arma (de fuego, blanca u objeto usado como arma), aunque no se use",
        "arma_en_hecho": "se usó o exhibió un arma durante el hecho denunciado",
        "amenaza_muerte": "amenaza de muerte contra alguien",
        "estrangulamiento": "intento de estrangulamiento o asfixia, por ejemplo agarrar del cuello",
        "amenaza_suicidio": "el denunciado amenaza con suicidarse",
    },
    "antecedentes": {
        "lesiones_previas": "lesiones sufridas en hechos anteriores",
        "golpes_previos": "golpes con el cuerpo en hechos anteriores",
        "denuncias_previas": "hubo denuncias anteriores contra esta persona",
        "boton_previo": "la persona denunciante tuvo o tiene botón antipánico",
        "incumplimiento_relatado": "el denunciado incumplió una medida judicial (restricción, exclusión)",
        "gravedad_inmediato": "el documento marca la gravedad como INMEDIATO",
    },
    "contexto": {
        "salud_mental": "se mencionan problemas de salud mental o tratamiento psiquiátrico",
        "consumo": "consumo de alcohol o drogas",
        "hijos_comun": "hijos en común entre el denunciante y el denunciado",
        "embarazo": "la víctima está embarazada",
        "nnya_presentes": "niñas, niños o adolescentes presentes durante el hecho",
        "separacion_reciente": "separación reciente o intento de terminar la relación",
    },
}


def nombres_grupos() -> list[str]:
    return list(GRUPOS)


def codigos() -> list[str]:
    return [codigo for grupo in GRUPOS.values() for codigo in grupo]
