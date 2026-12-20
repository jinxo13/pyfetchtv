import json
import logging
import threading
import time
from abc import ABC, abstractmethod
from threading import Thread

import websocket

logger = logging.getLogger(__name__)


class WsMessageHandler(ABC):
    """
    Maintains a websocket connection, pings the server periodically and reconnects: when the connection closes
    (after a short wait that grows while attempts keep failing), when a send fails, and when nothing at all has
    been received for longer than receive_timeout_sec (a socket that still sends but no longer receives).
    """
    RECONNECT_FIRST_SEC = 0.5  # wait before reconnecting after a close; doubles while attempts keep failing
    RECONNECT_MAX_SEC = 60.0
    RECEIVE_TIMEOUT_MAX_SEC = 900.0  # the silence allowed doubles after each reconnect that brings nothing, to this

    def __init__(self, name: str, ping_sec: int = 60):
        self.__connected = False
        self.__name = name
        self.__keep_alive = Thread(target=self._keep_alive, daemon=True)
        self.__message_socket_thread = Thread(daemon=True)
        self.__message_socket = None  # type: Optional[websocket.WebSocketApp]
        self.__ping_sec = ping_sec
        self.__stop = threading.Event()
        self.__lock = threading.RLock()
        self.__url = ''
        self.__headers = {}
        self.__cookie = ''
        self._clock = time.monotonic
        # Nothing received for this long, while pings go out every ping_sec, means a dead socket (two answers missed)
        self.receive_timeout_sec = 2 * ping_sec + 15
        self.__silence_allowed = self.receive_timeout_sec
        self.__last_received = self._clock()
        self.__attempts = 0  # reconnects since the socket last opened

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
        while not self.__stop.is_set():
            try:
                if self.__connected:
                    self.keep_alive()
                    self._check_receiving()
            except Exception:
                logger.error(f"{self.name} --> Keep alive failed", exc_info=True)
            if self.__stop.wait(self.__ping_sec):
                break

    def _check_receiving(self):
        """Reconnect if nothing at all has been received for longer than the silence allowed. Each such reconnect
        that brings nothing doubles the silence allowed (up to RECEIVE_TIMEOUT_MAX_SEC), so a box that is off does
        not cause a reconnect every few minutes; anything received puts it back to receive_timeout_sec."""
        silent = self._clock() - self.__last_received
        if not self.__connected or silent <= self.__silence_allowed:
            return
        logger.warning(f"{self.name} --> Nothing received for {silent:.0f} s: reconnecting")
        self.__silence_allowed = min(self.__silence_allowed * 2, self.RECEIVE_TIMEOUT_MAX_SEC)
        self.__last_received = self._clock()
        self.__reconnect(self.__message_socket)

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
            self.__attempts = 0
            self.__url = url
            self.__headers = headers
            self.__cookie = cookie
            self.__stop.clear()
            self.__start_socket()

    def __start_socket(self):
        self.__message_socket = self.__new_socket()
        self.__message_socket_thread = Thread(target=self.__message_socket.run_forever, daemon=True)
        self.__message_socket_thread.start()

    def __current(self, ws):
        return ws is self.__message_socket and not self.__stop.is_set()

    def __on_message(self, ws, message):
        if not self.__current(ws) or not self.__connected:
            return
        self.__last_received = self._clock()
        self.__silence_allowed = self.receive_timeout_sec
        try:
            self.on_message(message)
        except Exception:
            logger.error('Unexpected error calling on_message', exc_info=True)

    def __on_open(self, ws):
        if not self.__current(ws):
            return
        self.__connected = True
        self.__attempts = 0
        self.__last_received = self._clock()  # the silence is counted from here
        if not self.__keep_alive.is_alive():
            self.__keep_alive = Thread(target=self._keep_alive, daemon=True)
            self.__keep_alive.start()
        logger.info(f"{self.name} --> Ready to receive messages...")
        try:
            self.on_open()
        except Exception:
            logger.error('Unexpected error calling on_open', exc_info=True)

    def __on_error(self, ws, error):
        if not self.__current(ws):
            return
        try:
            self.on_error(error)
        except Exception:
            logger.error('Unexpected error calling on_error', exc_info=True)

    def __on_close(self, ws, status_code=None, message=None):
        logger.info(f"{self.name} --> Web socket closed ({status_code}) {message or ''}")
        # Reconnect when the current socket closes (also when an attempt to connect fails), not on close(), and not
        # for a socket already replaced. This runs on the socket's thread, which the reconnect waits for: use another.
        if self.__current(ws):
            self.__connected = False
            Thread(target=self.__reconnect_after, args=(ws, self._reconnect_delay()), daemon=True).start()

    def _reconnect_delay(self) -> float:
        """Seconds to wait before reconnecting after a close: short at first, doubling while attempts fail"""
        return min(self.RECONNECT_FIRST_SEC * 2 ** self.__attempts, self.RECONNECT_MAX_SEC)

    def __reconnect_after(self, failed, delay: float):
        if not self.__stop.wait(delay):
            self.__reconnect(failed)

    def __reconnect(self, failed):
        """Replace the socket `failed`, unless it has been replaced already (two reasons to reconnect at once
        make one reconnect) or the handler was closed"""
        with self.__lock:
            if self.__stop.is_set():
                return  # closed on purpose
            if failed is not self.__message_socket:
                return  # replaced already
            logger.info(f"{self.name} --> Trying to reconnect websocket....")
            self.__connected = False
            if self._reconnect_delay() < self.RECONNECT_MAX_SEC:
                self.__attempts += 1
            self.__message_socket = None  # its close is not one to reconnect for
            try:
                # cleanup old connection
                if failed:
                    failed.close()
            except Exception:
                logger.info(f"{self.name} --> Closing the old socket failed", exc_info=True)
            if self.__message_socket_thread is not threading.current_thread():
                self.__message_socket_thread.join(5)
            if not self.__stop.is_set():
                self.__start_socket()

    def send_message(self, message: dict):
        """
        Send a message, reconnecting (the message is not re-sent) if the socket is not usable.
        :return: True if the message was sent
        """
        sock = self.__message_socket
        try:
            sock.send(json.dumps(message))
            return True
        except Exception:
            logger.error(f"{self.name} --> Send message failed.", exc_info=True)
            if self.__connected:
                self.__reconnect(sock)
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
