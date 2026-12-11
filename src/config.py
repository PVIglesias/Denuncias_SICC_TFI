import os #es un modulo dentro de python. son herramientas que ya vienn incluidas en python, no hace falta instalarlas
#lo utilizamos para leer las variables del .env
from pathlib import Path
#también es un módulo que viene incluido en python, Sirve para trabajar con rutas de archivos y carpetas

from dotenv import load_dotenv
#esta no esta incluida en python, load_dotenv — es la función que sabe buscar el archivo .env y leer lo que escribiste ahí adentro 

load_dotenv()
#es para ejecutar la funcion Busca un archivo llamado .env
#Lo abre y lee cada línea, que tienen forma NOMBRE=valor 
#Por cada una, la deja disponible como lo que se llama una "variable de entorno" —
# un valorcito que cualquier parte del programa puede consultar después, sin tener que volver a abrir el archivo .env.


BASE_DIR = Path(__file__).resolve().parent.parent

GMAIL_ADDRESS = os.environ["GMAIL_ADDRESS"]
GMAIL_APP_PASSWORD = os.environ["GMAIL_APP_PASSWORD"]
IMAP_HOST = os.environ.get("IMAP_HOST", "imap.gmail.com")

IMAP_FOLDER = os.environ.get("IMAP_FOLDER", "INBOX")
# IMAP, es el protocolo para leer el mail desde el servidor. 
#Dentro de tu casilla hay varias "carpetas" (Recibidos, Enviados, Spam, Archivados...). 
#Esta variable le dice al programa cuál de esas carpetas tiene que mirar para buscar denuncias nuevas. "INBOX" es el nombre técnico estándar de la bandeja de entrada (recibidos).


DATA_DIR = BASE_DIR / os.environ.get("DATA_DIR", "data")
DATA_DIR.mkdir(parents=True, exist_ok=True)



ALLOWED_EXTENSIONS = {".pdf", ".docx"}

# OCR (solo se usa como respaldo si un PDF no tiene texto seleccionable, ej. escaneado)
TESSERACT_CMD = os.environ.get("TESSERACT_CMD")  # ej: C:\Program Files\Tesseract-OCR\tesseract.exe
POPPLER_PATH = os.environ.get("POPPLER_PATH")  # ej: C:\poppler\Library\bin
OCR_LANG = os.environ.get("OCR_LANG", "spa")
#TESSERACT_CMD: dónde está instalado el programa que hace el reconocimiento.
#POPPLER_PATH: dónde está el programa que convierte cada página del PDF en una imagen (paso previo necesario para que Tesseract la pueda "leer").
#OCR_LANG: en qué idioma buscar las letras (spa = español).
#La diferencia está en cómo se lee la variable:
#os.environ["X"] exige que exista. Si falta, el programa se corta con un error.
#os.environ.get("X") es más tolerante. Si falta, devuelve None (vacío) y sigue.



# Base de datos (PostgreSQL)
DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = os.environ.get("DB_PORT", "5432")
DB_NAME = os.environ["DB_NAME"]
DB_USER = os.environ["DB_USER"]
DB_PASSWORD = os.environ["DB_PASSWORD"]

# IA (Gemini, para el analisis de indicadores)
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")

#elegimos ese modelo porque el 3.8 comun flash tiene por minuto 5 consultas, y este tiene por minuto 15. 
#segun los indicadores de gravedad, por denuncia utiliza 5 consutlas. 
#entonces no se satura. Por eso pasamos al otro modelo.
#este modelo es gratis, es el que nos dijo Lou

# Si es "true", el analisis lo hace un agente de LangChain que elige que herramientas usar.
# Si es "false", se usa el flujo fijo de siempre (siempre las mismas consultas, en el mismo orden).
# El agente gasta aproximadamente el doble de consultas a Gemini por denuncia.
USAR_AGENTE = os.environ.get("USAR_AGENTE", "true").strip().lower() in ("1", "true", "si", "sí")