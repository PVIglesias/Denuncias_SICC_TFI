-- Modelo centrado en la PERSONA: cada persona se carga una sola vez y en "participaciones"
-- se anota en que denuncia o expediente participo y con que rol.
-- (Las tablas de la primera etapa se conservan en el schema "etapa1": ver src/migrar_etapa1.py)

CREATE TABLE IF NOT EXISTS correos_recibidos (
    id SERIAL PRIMARY KEY,
    remitente TEXT,
    asunto TEXT,
    cuerpo_mail TEXT,
    fecha_recibido TIMESTAMP
);

CREATE TABLE IF NOT EXISTS personas (
    id SERIAL PRIMARY KEY,
    apellido TEXT,
    nombre TEXT,
    dni TEXT,                                        -- solo numeros
    dni_variantes TEXT[] NOT NULL DEFAULT '{}',      -- otras formas en que aparecio escrito
    edad INTEGER,
    telefono TEXT,
    domicilio TEXT,
    origen TEXT NOT NULL CHECK (origen IN ('SAC', 'denuncia')),
    creada TIMESTAMP NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS personas_dni_idx ON personas (dni);

CREATE TABLE IF NOT EXISTS denuncias (
    id SERIAL PRIMARY KEY,
    correo_id INTEGER REFERENCES correos_recibidos(id),
    expediente_sac TEXT,                             -- sin FK: la denuncia puede llegar antes que el expediente
    expediente_n TEXT,
    unidad_judicial TEXT,
    fecha_hechos DATE,
    fecha_denuncia DATE,
    localidad TEXT,
    relato_completo TEXT,
    requiere_revision BOOLEAN NOT NULL DEFAULT FALSE,
    chroma_uid TEXT
);

-- Control de repetidos
ALTER TABLE denuncias ADD COLUMN IF NOT EXISTS huella TEXT;            -- resumen del texto de los adjuntos
ALTER TABLE denuncias ADD COLUMN IF NOT EXISTS ampliacion_de INTEGER REFERENCES denuncias(id);
ALTER TABLE denuncias ADD COLUMN IF NOT EXISTS resumen TEXT;           -- frase de la ficha, escrita por la IA
CREATE INDEX IF NOT EXISTS denuncias_huella_idx ON denuncias (huella);

-- Lo que llego repetido y no se registro de nuevo: queda constancia.
CREATE TABLE IF NOT EXISTS descartes (
    id SERIAL PRIMARY KEY,
    tipo TEXT NOT NULL CHECK (tipo IN ('denuncia', 'operación SAC')),
    referencia TEXT,                                 -- expediente (denuncia) o id de operacion (SAC)
    motivo TEXT NOT NULL,
    denuncia_original_id INTEGER REFERENCES denuncias(id),
    correo_remitente TEXT,
    correo_asunto TEXT,
    correo_fecha TIMESTAMP,
    texto TEXT,
    fecha TIMESTAMP NOT NULL DEFAULT now()
);

-- Expedientes distintos que son del mismo hecho (por ejemplo, la causa penal y la de VF).
CREATE TABLE IF NOT EXISTS relaciones_expedientes (
    id SERIAL PRIMARY KEY,
    expediente TEXT NOT NULL,                        -- sin FK: el de una denuncia puede no haber llegado por SAC
    paralelo TEXT NOT NULL,
    criterio TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'confirmada' CHECK (estado IN ('confirmada', 'por revisar', 'descartada')),
    fecha TIMESTAMP NOT NULL DEFAULT now(),
    UNIQUE (expediente, paralelo)
);

CREATE TABLE IF NOT EXISTS expedientes (
    nro TEXT PRIMARY KEY,                            -- texto: hay numeros que empiezan con 0
    fuero TEXT,
    organismo TEXT,
    caratula TEXT
);

CREATE TABLE IF NOT EXISTS participaciones (
    id SERIAL PRIMARY KEY,
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    denuncia_id INTEGER REFERENCES denuncias(id),
    expediente_nro TEXT REFERENCES expedientes(nro),
    rol TEXT NOT NULL CHECK (rol IN ('denunciado', 'denunciante', 'afectado', 'protegido')),
    rol_detalle TEXT,                                -- como figura en la denuncia: "DENUNCIANTE Y VÍCTIMA"
    vinculo_con_denunciado TEXT,
    CHECK ((denuncia_id IS NULL) <> (expediente_nro IS NULL)),   -- es de una denuncia O de un expediente
    UNIQUE (persona_id, denuncia_id, rol),
    UNIQUE (persona_id, expediente_nro, rol)
);

-- Cada comunicacion del SAC. La clave es el id de operacion: si llega dos veces, no se duplica.
CREATE TABLE IF NOT EXISTS operaciones_sac (
    id_operacion TEXT PRIMARY KEY,
    expediente_nro TEXT NOT NULL REFERENCES expedientes(nro),
    codigo TEXT NOT NULL,
    operacion TEXT,
    persona_afectada_id INTEGER NOT NULL REFERENCES personas(id),
    persona_protegida_id INTEGER REFERENCES personas(id),
    fecha_firma DATE,
    fecha_notificacion DATE,                         -- vacia = dictada y todavia sin notificar
    fecha_vencimiento DATE,
    prorroga_de TEXT[],
    cancela_a TEXT,
    detalle TEXT,
    recibida TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS indicadores_gravedad (
    denuncia_id INTEGER PRIMARY KEY REFERENCES denuncias(id),
    armas_mencionadas BOOLEAN,
    golpes_hechos_anteriores BOOLEAN,
    lesiones_previas BOOLEAN,
    denuncias_previas BOOLEAN,
    salud_mental BOOLEAN,
    boton_antipanico TEXT,
    consumo_sustancias BOOLEAN,
    clase_violencia TEXT[],
    cantidad_hijos INTEGER,
    hijos_en_comun BOOLEAN
);

CREATE TABLE IF NOT EXISTS reporte_indicadores (
    id SERIAL PRIMARY KEY,
    denuncia_id INTEGER NOT NULL REFERENCES denuncias(id),
    indicador TEXT NOT NULL,
    presente BOOLEAN,
    cantidad_menciones INTEGER,
    valor TEXT,
    menciones JSONB,
    camino1_presente BOOLEAN,
    coincide BOOLEAN
);

CREATE TABLE IF NOT EXISTS auditoria_ia (
    id SERIAL PRIMARY KEY,
    denuncia_id INTEGER NOT NULL REFERENCES denuncias(id),
    indicador TEXT NOT NULL,
    modelo TEXT NOT NULL,
    prompt TEXT,
    fragmentos_recuperados JSONB,
    respuesta JSONB,
    error TEXT,
    fecha TIMESTAMP NOT NULL DEFAULT now()
);

-- Personas parecidas que NO se unieron solas: las revisa una persona.
CREATE TABLE IF NOT EXISTS posibles_coincidencias (
    id SERIAL PRIMARY KEY,
    denuncia_id INTEGER NOT NULL REFERENCES denuncias(id),
    persona_id INTEGER NOT NULL REFERENCES personas(id),             -- la que se creo con esta denuncia
    persona_candidata_id INTEGER NOT NULL REFERENCES personas(id),   -- a quien se parece
    puntaje NUMERIC(4,3),
    documento TEXT,
    similitud_nombre NUMERIC(4,3),
    similitud_domicilio NUMERIC(4,3),
    motivo TEXT,
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'confirmada', 'descartada')),
    fecha TIMESTAMP NOT NULL DEFAULT now(),
    UNIQUE (denuncia_id, persona_id, persona_candidata_id)
);
