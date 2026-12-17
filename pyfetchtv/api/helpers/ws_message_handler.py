import json
import logging
import threading
from abc import ABC, abstractmethod
from threading import Thread

import websocket

logger = logging.getLogger(__name__)


class WsMessageHandler(ABC):
    """
    Maintains a websocket connection, pings the server periodically and reconnects
    when the connection is found to be closed.
    """

    def __init__(self, name: str, ping_sec: int = 60):
        self.__connected = False
        self.__name = name
        self.__keep_alive = Thread(target=self._keep_alive, daemon=True)
        self.__message_socket_thread = Thread(target=self.__start, daemon=True)
        self.__message_socket = None  # type: Optional[websocket.WebSocketApp]
        self.__ping_sec = ping_sec
        self.__stop = threading.Event()
        self.__lock = threading.RLock()
        self.__url = ''
        self.__headers = {}
        self.__cookie = ''

    @property
    def name(self):
        return self.__name

    @property
    def is_connected(self):
        return self.__connected

    @abstractmethod
    def on_message(self, message: str):
        pass

    @abstractmethod
    def on_open(self):
        pass

    @abstractmethod
    def on_error(self, error: str):
        pass

    @abstractmethod
    def keep_alive(self):
        pass

    def _keep_alive(self):
        # Ping every ping_sec, until closed. A failing ping must not end the loop.
        while self.__connected:
            try:
                self.keep_alive()
            except Exception:
                logger.error(f"{self.name} --> Keep alive failed", exc_info=True)
            if self.__stop.wait(self.__ping_sec):
                break

    def __new_socket(self) -> websocket.WebSocketApp:
        return websocket.WebSocketApp(
            url=self.__url,
            header=self.__headers,
            cookie=self.__cookie,
            on_message=self.__on_message,
            on_open=self.__on_open,
            on_error=self.__on_error,
            on_close=self.__on_close
        )

    def connect(self,
                url: str,
                headers: dict = None,
                cookie: str = ''
                ):
        with self.__lock:
            if self.__message_socket_thread.is_alive():
                logger.warning(f"{self.name} --> Already connected, ignoring connect request")
                return
            self.__url = url
            self.__headers = headers
            self.__cookie = cookie
            self.__stop.clear()
            self.__message_socket = self.__new_socket()
            self.__message_socket_thread = Thread(target=self.__start, daemon=True)
            self.__message_socket_thread.start()

    def __on_message(self, ws, message):
        try:
            self.on_message(message)
        except Exception:
            logger.error('Unexpected error calling on_message', exc_info=True)

    def __start(self):
        self.__message_socket.run_forever()

    def __on_open(self, ws):
        self.__connected = True
        if not self.__keep_alive.is_alive():
            self.__keep_alive = Thread(target=self._keep_alive, daemon=True)
            self.__keep_alive.start()
        logger.info(f"{self.name} --> Ready to receive messages...")
        try:
            self.on_open()
        except Exception:
            logger.error('Unexpected error calling on_open', exc_info=True)

    def __on_error(self, ws, error):
        try:
            self.on_error(error)
        except Exception:
            logger.error('Unexpected error calling on_error', exc_info=True)

    def __on_close(self, ws, status_code=None, message=None):
        logger.info(f"{self.name} --> Web socket closed ({status_code}) {message or ''}")

    def __reconnect(self):
        with self.__lock:
            if self.__stop.is_set():
                return  # closed on purpose
            logger.info(f"{self.name} --> Trying to reconnect websocket....")
            try:
                # cleanup old connection
                if self.__message_socket:
                    self.__message_socket.close()
            except Exception:
                logger.info(f"{self.name} --> Closing the old socket failed", exc_info=True)
            self.__message_socket_thread.join(5)
            self.__message_socket = self.__new_socket()
            self.__message_socket_thread = Thread(target=self.__start, daemon=True)
            self.__message_socket_thread.start()

    def send_message(self, message: dict):
        """
        Send a message, reconnecting (the message is not re-sent) if the socket is not usable.
        :return: True if the message was sent
        """
        try:
            self.__message_socket.send(json.dumps(message))
            return True
        except Exception:
            logger.error(f"{self.name} --> Send message failed.", exc_info=True)
            if self.__connected:
                self.__reconnect()
            return False

    def close(self):
        logger.info(f"{self.name} --> Stopped receiving messages.")
        self.__connected = False
        self.__stop.set()
        try:
            if self.__message_socket:
                self.__message_socket.close()
        except Exception:
            logger.info(f"{self.name} --> Closing the socket failed", exc_info=True)
        for thread in (self.__message_socket_thread, self.__keep_alive):
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(10)
