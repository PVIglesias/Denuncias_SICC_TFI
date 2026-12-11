"""Mueve las tablas de la primera etapa al schema "etapa1" y crea las tablas nuevas.

NO borra nada: las tablas (con sus datos) cambian de "carpeta" dentro de la misma base. Se hace en
una sola transacción: si algo falla, no se mueve ninguna. Se puede correr más de una vez.

    python -m src.migrar_etapa1
"""
from . import db

ESQUEMA_VIEJO = "etapa1"
_TABLAS_ETAPA1 = [
    "correos_recibidos", "denunciados", "denunciantes", "casos", "denuncias",
    "indicadores_gravedad", "reporte_indicadores", "auditoria_ia", "posibles_coincidencias",
]


def _existe(cur, esquema: str, tabla: str) -> bool:
    cur.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name=%s", (esquema, tabla))
    return cur.fetchone() is not None


def _contar(cur, esquema: str, tabla: str) -> int:
    cur.execute(f'SELECT COUNT(*) FROM {esquema}."{tabla}"')
    return cur.fetchone()[0]


def mover_tablas() -> dict[str, int]:
    """Devuelve {tabla: filas} de lo que se movió (vacío si no había nada para mover)."""
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            # La señal de que la base todavía está con el modelo viejo es la tabla "denunciados".
            if not _existe(cur, "public", "denunciados"):
                return {}
            if any(_existe(cur, ESQUEMA_VIEJO, t) for t in _TABLAS_ETAPA1):
                raise RuntimeError(f'El schema "{ESQUEMA_VIEJO}" ya tiene tablas: no se mueve nada.')
            presentes = [t for t in _TABLAS_ETAPA1 if _existe(cur, "public", t)]
            antes = {t: _contar(cur, "public", t) for t in presentes}
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {ESQUEMA_VIEJO}")
            for tabla in presentes:
                cur.execute(f'ALTER TABLE public."{tabla}" SET SCHEMA {ESQUEMA_VIEJO}')
            despues = {t: _contar(cur, ESQUEMA_VIEJO, t) for t in presentes}
            if antes != despues:
                raise RuntimeError(f"Las cantidades no coinciden ({antes} / {despues}): no se mueve nada.")
        conn.commit()
        return despues
    finally:
        conn.close()   # sin commit, PostgreSQL deshace todo


if __name__ == "__main__":
    movidas = mover_tablas()
    if movidas:
        print(f'Tablas movidas al schema "{ESQUEMA_VIEJO}" (filas conservadas):')
        for tabla, filas in movidas.items():
            print(f"  {tabla:<24}{filas}")
    else:
        print("No había tablas de la primera etapa para mover.")
    db.create_tables()
    print("Tablas nuevas creadas (o ya existentes).")
