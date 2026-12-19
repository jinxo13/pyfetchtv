import threading
import unittest
from unittest.mock import patch

import websocket

from pyfetchtv.api.helpers import ws_message_handler
from pyfetchtv.api.helpers.ws_message_handler import WsMessageHandler

WAIT = 5


class FakeSocket:
    """Stands in for websocket.WebSocketApp. run_forever blocks until close() is called."""
    instances = []

    def __init__(self, **kwargs):
        self.callbacks = kwargs
        self.sent = []
        self.send_error = None
        self.closed = threading.Event()
        self.started = threading.Event()
        FakeSocket.instances.append(self)

    def run_forever(self):
        self.started.set()
        self.closed.wait(WAIT)

    def send(self, text):
        if self.send_error:
            raise self.send_error
        self.sent.append(text)

    def close(self):
        self.closed.set()


class Handler(WsMessageHandler):
    def __init__(self, ping_sec=60):
        super().__init__("test", ping_sec)
        self.messages, self.errors, self.pings = [], [], 0
        self.opened = threading.Event()
        self.pinged = threading.Event()
        self.fail_callbacks = False
        self.fail_ping = False

    def on_message(self, message):
        if self.fail_callbacks:
            raise RuntimeError("boom")
        self.messages.append(message)

    def on_open(self):
        if self.fail_callbacks:
            raise RuntimeError("boom")
        self.opened.set()

    def on_error(self, error):
        if self.fail_callbacks:
            raise RuntimeError("boom")
        self.errors.append(error)

    def keep_alive(self):
        self.pings += 1
        self.pinged.set()
        if self.fail_ping:
            raise RuntimeError("ping failed")


@patch.object(ws_message_handler.websocket, "WebSocketApp", FakeSocket)
class WsHandlerTests(unittest.TestCase):
    def setUp(self):
        FakeSocket.instances = []
        self.handler = Handler()
        self.addCleanup(self.handler.close)

    def connect(self):
        self.handler.connect("wss://example.invalid", {"h": "v"}, "auth=1")
        sock = FakeSocket.instances[-1]
        self.assertTrue(sock.started.wait(WAIT))
        return sock

    def open(self, sock):
        sock.callbacks["on_open"](sock)
        self.assertTrue(self.handler.opened.wait(WAIT))

    def test_connect_passes_url_headers_and_cookie(self):
        sock = self.connect()
        self.assertEqual(sock.callbacks["url"], "wss://example.invalid")
        self.assertEqual(sock.callbacks["header"], {"h": "v"})
        self.assertEqual(sock.callbacks["cookie"], "auth=1")
        self.assertFalse(self.handler.is_connected)
        self.open(sock)
        self.assertTrue(self.handler.is_connected)

    def test_connect_twice_is_ignored(self):
        self.connect()
        with self.assertLogs(ws_message_handler.logger, "WARNING"):
            self.handler.connect("wss://other.invalid")
        self.assertEqual(len(FakeSocket.instances), 1)

    def test_messages_are_passed_on_and_callback_errors_are_contained(self):
        sock = self.connect()
        sock.callbacks["on_message"](sock, "hello")
        self.assertEqual(self.handler.messages, ["hello"])
        sock.callbacks["on_error"](sock, "oops")
        self.assertEqual(self.handler.errors, ["oops"])
        sock.callbacks["on_close"](sock, 1000, "bye")  # only logs
        self.handler.fail_callbacks = True
        with self.assertLogs(ws_message_handler.logger, "ERROR") as logs:
            sock.callbacks["on_message"](sock, "x")
            sock.callbacks["on_error"](sock, "x")
            sock.callbacks["on_open"](sock)
        self.assertEqual(len(logs.output), 3)

    def wait_for_pings(self, handler, count):
        pause = threading.Event()
        for _ in range(500):
            if handler.pings >= count:
                break
            pause.wait(0.01)

    def test_keep_alive_repeats_and_survives_errors(self):
        # A failing ping used to end the loop for good
        handler = Handler(ping_sec=0.01)
        handler.fail_ping = True
        self.addCleanup(handler.close)
        handler.connect("wss://example.invalid")
        with self.assertLogs(ws_message_handler.logger, "ERROR"):
            FakeSocket.instances[-1].callbacks["on_open"](None)
            self.wait_for_pings(handler, 3)
        self.assertGreaterEqual(handler.pings, 3)
        self.assertTrue(handler.is_connected)

    def test_send_message(self):
        sock = self.connect()
        self.assertTrue(self.handler.send_message({"a": 1}))
        self.assertEqual(sock.sent, ['{"a": 1}'])

    def test_send_before_connect_does_not_raise(self):
        with self.assertLogs(ws_message_handler.logger, "ERROR"):
            self.assertFalse(self.handler.send_message({"a": 1}))
        self.assertEqual(FakeSocket.instances, [])  # not connected, so nothing to reconnect

    def test_failed_send_reconnects_for_any_error(self):
        # Previously only WebSocketConnectionClosedException reconnected, anything else escaped
        for error in (websocket.WebSocketConnectionClosedException("closed"), OSError("reset"), AttributeError("x")):
            with self.subTest(error=type(error).__name__):
                FakeSocket.instances = []
                handler = Handler()
                self.addCleanup(handler.close)
                handler.connect("wss://example.invalid")
                old = FakeSocket.instances[-1]
                old.callbacks["on_open"](old)
                old.send_error = error
                with self.assertLogs(ws_message_handler.logger, "ERROR"):
                    self.assertFalse(handler.send_message({"a": 1}))
                self.assertEqual(len(FakeSocket.instances), 2)
                self.assertTrue(old.closed.is_set())
                self.assertTrue(FakeSocket.instances[1].started.wait(WAIT))

    def test_reconnect_survives_a_failing_close(self):
        sock = self.connect()
        self.open(sock)
        sock.send_error = OSError("reset")
        sock.close = lambda: (_ for _ in ()).throw(OSError("close failed"))
        sock.closed.set()
        with self.assertLogs(ws_message_handler.logger, "INFO"):
            self.handler.send_message({"a": 1})
        self.assertEqual(len(FakeSocket.instances), 2)

    def test_no_reconnect_after_close(self):
        sock = self.connect()
        self.open(sock)
        self.handler.close()
        self.assertFalse(self.handler.is_connected)
        sock.send_error = OSError("closed")
        with self.assertLogs(ws_message_handler.logger, "ERROR"):
            self.handler.send_message({"a": 1})
        self.assertEqual(len(FakeSocket.instances), 1)

    def test_reconnect_is_refused_once_closed(self):
        sock = self.connect()
        self.handler.close()
        self.handler._WsMessageHandler__reconnect(sock)
        self.assertEqual(len(FakeSocket.instances), 1)

    def test_close_stops_the_threads(self):
        sock = self.connect()
        self.open(sock)
        self.handler.close()
        self.assertTrue(sock.closed.is_set())
        self.assertFalse(self.handler._WsMessageHandler__keep_alive.is_alive())
        self.assertFalse(self.handler._WsMessageHandler__message_socket_thread.is_alive())

    def test_close_when_never_connected_and_when_socket_close_fails(self):
        self.handler.close()
        sock = self.connect()
        sock.close = lambda: (_ for _ in ()).throw(OSError("close failed"))
        sock.closed.set()
        self.handler.close()

    def test_threads_do_not_block_interpreter_exit(self):
        self.connect()
        self.assertTrue(self.handler._WsMessageHandler__message_socket_thread.daemon)
        self.assertTrue(self.handler._WsMessageHandler__keep_alive.daemon)

    def test_reconnect_after_close_is_allowed(self):
        sock = self.connect()
        self.handler.close()
        sock.closed.wait(WAIT)
        self.handler._WsMessageHandler__message_socket_thread.join(WAIT)
        sock2 = self.connect()
        self.assertIsNot(sock, sock2)

    # Reconnecting when the socket closes

    def wait_for_sockets(self, count, tries=500):
        """How many sockets there are once there are `count` (or the tries, 10 ms apart, run out)"""
        pause = threading.Event()
        for _ in range(tries):
            if len(FakeSocket.instances) >= count:
                break
            pause.wait(0.01)
        return len(FakeSocket.instances)

    def quick(self):
        self.handler.RECONNECT_FIRST_SEC = 0.01

    def test_a_closed_socket_is_replaced_without_waiting_for_a_send(self):
        # It used to stay closed until the next send (often the next ping, up to ping_sec later) failed
        self.quick()
        sock = self.connect()
        self.open(sock)
        with self.assertLogs(ws_message_handler.logger, "INFO") as logs:
            sock.callbacks["on_close"](sock, None, None)
            self.assertEqual(self.wait_for_sockets(2), 2)
        self.assertIn("Trying to reconnect", "\n".join(logs.output))
        self.assertTrue(FakeSocket.instances[1].started.wait(WAIT))

    def test_no_reconnect_for_a_socket_that_never_opened_before_the_first_open(self):
        self.quick()
        sock = self.connect()
        sock.callbacks["on_close"](sock, None, None)  # connect() failed: the caller sees is_connected False
        self.assertEqual(self.wait_for_sockets(2, tries=20), 1)  # the reconnect would come in 10 ms

    def test_no_reconnect_when_closed_on_purpose(self):
        self.quick()
        sock = self.connect()
        self.open(sock)
        self.handler.close()
        sock.callbacks["on_close"](sock, 1000, "bye")
        self.assertEqual(self.wait_for_sockets(2, tries=20), 1)  # the reconnect would come in 10 ms

    def test_the_close_of_a_replaced_socket_is_ignored(self):
        # A failed send replaces the socket; the old socket's close must not start a second reconnect
        self.quick()
        old = self.connect()
        self.open(old)
        old.send_error = OSError("reset")
        with self.assertLogs(ws_message_handler.logger, "ERROR"):
            self.assertFalse(self.handler.send_message({"a": 1}))
        self.assertEqual(len(FakeSocket.instances), 2)
        old.callbacks["on_close"](old, None, None)
        self.assertEqual(self.wait_for_sockets(3, tries=20), 2)

    def test_two_reasons_to_reconnect_make_one_reconnect(self):
        old = self.connect()
        self.open(old)
        self.handler._WsMessageHandler__reconnect(old)
        self.handler._WsMessageHandler__reconnect(old)  # e.g. a failed send right after the close
        self.assertEqual(len(FakeSocket.instances), 2)

    def test_a_failed_attempt_is_retried_after_a_growing_wait(self):
        sock = self.connect()
        self.open(sock)
        self.assertEqual(self.handler._reconnect_delay(), 0.5)
        self.handler._WsMessageHandler__reconnect(sock)
        self.assertEqual(self.handler._reconnect_delay(), 1.0)  # the new one has not opened yet
        for _ in range(10):
            self.handler._WsMessageHandler__reconnect(FakeSocket.instances[-1])
        self.assertEqual(self.handler._reconnect_delay(), 60.0)
        self.open(FakeSocket.instances[-1])
        self.assertEqual(self.handler._reconnect_delay(), 0.5)

    def test_a_failed_attempt_reconnects_again(self):
        # Before, an attempt that failed to connect left no socket at all until the next send
        self.quick()
        sock = self.connect()
        self.open(sock)
        with self.assertLogs(ws_message_handler.logger, "INFO"):
            sock.callbacks["on_close"](sock, None, None)
            self.assertEqual(self.wait_for_sockets(2), 2)
            attempt = FakeSocket.instances[1]
            self.assertTrue(attempt.started.wait(WAIT))
            attempt.callbacks["on_close"](attempt, None, None)  # it could not connect
            self.assertEqual(self.wait_for_sockets(3), 3)


class ReceiveWatchdogTests(unittest.TestCase):
    """A socket that still sends but receives nothing (seen live: five minutes without a word, no error) is replaced"""

    def setUp(self):
        patcher = patch.object(ws_message_handler.websocket, "WebSocketApp", FakeSocket)
        patcher.start()
        self.addCleanup(patcher.stop)
        FakeSocket.instances = []
        self.now = [1000.0]
        self.handler = Handler(ping_sec=30)
        self.handler._clock = lambda: self.now[0]
        self.addCleanup(self.handler.close)
        self.handler.connect("wss://example.invalid")
        self.sock = FakeSocket.instances[-1]
        self.assertTrue(self.sock.started.wait(WAIT))
        self.sock.callbacks["on_open"](self.sock)

    def check(self):
        self.handler._check_receiving()
        return len(FakeSocket.instances)

    def test_the_timeout_follows_the_ping_interval(self):
        self.assertEqual(self.handler.receive_timeout_sec, 75)
        self.assertEqual(Handler(ping_sec=60).receive_timeout_sec, 135)

    def test_silence_within_the_timeout_is_fine(self):
        self.now[0] += 75
        self.assertEqual(self.check(), 1)

    def test_a_silent_socket_is_replaced(self):
        self.now[0] += 76
        with self.assertLogs(ws_message_handler.logger, "WARNING") as logs:
            self.assertEqual(self.check(), 2)
        self.assertIn("Nothing received for 76 s", logs.output[0])
        self.assertTrue(self.sock.closed.is_set())

    def test_anything_received_counts(self):
        self.now[0] += 70
        self.sock.callbacks["on_message"](self.sock, "another client's ping")
        self.now[0] += 70
        self.assertEqual(self.check(), 1)

    def test_the_silence_allowed_doubles_while_reconnects_bring_nothing_and_resets_on_a_message(self):
        # A box that is off answers nothing: no reconnect every few minutes for that
        self.now[0] += 76
        with self.assertLogs(ws_message_handler.logger, "WARNING"):
            self.assertEqual(self.check(), 2)
        FakeSocket.instances[-1].callbacks["on_open"](FakeSocket.instances[-1])
        self.now[0] += 140
        self.assertEqual(self.check(), 2)  # 150 s allowed now
        self.now[0] += 11
        with self.assertLogs(ws_message_handler.logger, "WARNING"):
            self.assertEqual(self.check(), 3)
        newest = FakeSocket.instances[-1]
        newest.callbacks["on_open"](newest)
        newest.callbacks["on_message"](newest, "PONG")
        self.now[0] += 76
        with self.assertLogs(ws_message_handler.logger, "WARNING"):
            self.assertEqual(self.check(), 4)  # back to 75 s

    def test_the_silence_allowed_stops_growing(self):
        for _ in range(12):
            self.now[0] += 10_000
            with self.assertLogs(ws_message_handler.logger, "WARNING"):
                self.handler._check_receiving()
        self.now[0] += 900
        count = len(FakeSocket.instances)
        self.assertEqual(self.check(), count)
        self.now[0] += 1
        with self.assertLogs(ws_message_handler.logger, "WARNING"):
            self.assertEqual(self.check(), count + 1)

    def test_no_check_once_closed(self):
        self.handler.close()
        self.now[0] += 1000
        self.assertEqual(self.check(), 1)

    def test_the_ping_loop_checks(self):
        handler = Handler(ping_sec=0.01)
        handler.receive_timeout_sec = 0
        handler._WsMessageHandler__silence_allowed = 0.0
        self.addCleanup(handler.close)
        before = len(FakeSocket.instances)
        handler.connect("wss://example.invalid")
        sock = FakeSocket.instances[-1]
        self.assertTrue(sock.started.wait(WAIT))
        with self.assertLogs(ws_message_handler.logger, "WARNING"):
            sock.callbacks["on_open"](sock)
            pause = threading.Event()
            for _ in range(500):
                if len(FakeSocket.instances) > before + 1:
                    break
                pause.wait(0.01)
        self.assertGreater(len(FakeSocket.instances), before + 1)
