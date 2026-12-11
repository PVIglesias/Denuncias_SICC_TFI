import logging
import time

from imapclient import IMAPClient
from imapclient.exceptions import IMAPClientError

from . import config
from .email_processor import process_new_messages

logger = logging.getLogger(__name__)

IDLE_TIMEOUT_SECONDS = 60 * 24  # Gmail suele cortar el IDLE cerca de los 29 min
#Bueno, los servidores de mail (Gmail, Outlook, etc.) no dejan una conexión IDLE abierta para siempre — 
#la cortan después de un rato (el comentario dice que Gmail la corta cerca de los 29 minutos).
# Entonces nosotros, para no esperar a que nos corten la conexión de golpe, decidimos renovarla nosotros mismos un poco antes — cada 24 minutos, cerramos ese "modo escucha" y lo volvemos a abrir. Es más prolijo que esperar a que falle.


def _connect() -> IMAPClient:
    client = IMAPClient(config.IMAP_HOST, ssl=True)
    client.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
    client.select_folder(config.IMAP_FOLDER)
    return client


def listen_forever():
    backoff = 5
    while True:
        try:
            client = _connect()
            logger.info(
                "Conectado a %s, escuchando la carpeta '%s'",
                config.IMAP_HOST,
                config.IMAP_FOLDER,
            )
            backoff = 5

            process_new_messages(client)  # procesa lo que ya estaba sin leer al arrancar

            while True:
                client.idle()
                try:
                    client.idle_check(timeout=IDLE_TIMEOUT_SECONDS)
                finally:
                    client.idle_done()
                process_new_messages(client)

        except (IMAPClientError, OSError) as exc:
            logger.warning("Conexion perdida (%s); reintentando en %ss", exc, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 300)
