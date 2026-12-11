import logging

from .email_listener import listen_forever


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    try:
        listen_forever()
    except KeyboardInterrupt:
        logging.info("Detenido por el usuario.")


if __name__ == "__main__":
    main()
