import json
import unittest
from unittest.mock import MagicMock

from pyfetchtv.api import fetchtv_messages
from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_box_interface import RecordProgramParameters, RecordSeriesParameters
from pyfetchtv.api.fetchtv_interface import SubscriberMessage
from pyfetchtv.api.fetchtv_messages import FetchTvMessageHandler
from pyfetchtv.tests import fixtures
from pyfetchtv.tests.fixtures import envelope

TID = fixtures.TERMINAL_ID


class SendTests(unittest.TestCase):
    def setUp(self):
        self.handler = FetchTvMessageHandler("test", MagicMock())
        self.sent = []
        self.handler.send_message = self.sent.append

    def last(self):
        return self.sent[-1]["message"]

    def test_message_envelope(self):
        self.handler.send_ping(TID)
        msg = self.sent[0]
        self.assertEqual(msg["to"], TID)
        self.assertEqual(msg["message"]["type"], "PING")
        self.assertTrue(msg["message"]["onlyPairedSetTopBox"])
        self.assertTrue(msg["message"]["data"]["messageId"].startswith(TID + "_"))

    def test_message_ids_are_unique_even_within_a_millisecond(self):
        for _ in range(50):
            self.handler.send_ping(TID)
        ids = {m["message"]["data"]["messageId"] for m in self.sent}
        self.assertEqual(len(ids), 50)

    def test_simple_messages(self):
        for call, expected in ((self.handler.send_is_alive, "ARE_YOU_ALIVE"),
                               (self.handler.send_media_state, "MEDIA_STATE"),
                               (self.handler.send_future_recordings, "FUTURE_RECORDINGS_LIST")):
            call(TID)
            self.assertEqual(self.last()["type"], expected)

    def test_remote_key(self):
        self.handler.send_remote_key(TID, RemoteKey.Record)
        self.assertEqual(self.last()["keyName"], str(RemoteKey.Record.value))
        self.assertEqual(len(self.sent), 1)

    def test_stop_key_also_requests_the_media_state(self):
        self.handler.send_remote_key(TID, RemoteKey.Stop)
        self.assertEqual([m["message"]["type"] for m in self.sent], ["KEYEVENT", "MEDIA_STATE"])

    def test_keycode(self):
        self.handler.send_keycode(TID, "a")
        self.assertEqual(self.last()["keyCode"], 97)
        with self.assertRaises(ValueError):
            self.handler.send_keycode(TID, "")

    def test_play_channel_and_delete(self):
        self.handler.play_channel(TID, "10")
        self.assertEqual(self.last()["channelId"], 10)
        self.handler.send_delete_recordings(TID, [1, 2])
        self.assertEqual(self.last()["recordingIds"], [1, 2])
        self.assertEqual(self.last()["data"]["recordingIds"], [1, 2])
        self.assertIn("messageId", self.last()["data"])

    def test_recording_requests(self):
        params = RecordProgramParameters("10", "e1", "p1", lead_time_min=1, lag_time_min=2, protect_item=True)
        self.handler.record_program(TID, params)
        self.assertEqual((self.last()["programId"], self.last()["epgProgramId"], self.last()["protected"]),
                         ("p1", "e1", True))
        self.handler.cancel_recording(TID, "p1")
        self.assertEqual((self.last()["type"], self.last()["programId"]), ("RECORD_PROGRAM_CANCEL", "p1"))
        self.handler.cancel_series(TID, "p1", "S1")
        self.assertEqual((self.last()["type"], self.last()["seriesLinkId"]), ("DISABLE_SERIES_TAG", "S1"))
        self.handler.record_series(TID, RecordSeriesParameters("S1", "10", "e1", "p1", num_episodes_to_keep=3))
        self.assertEqual((self.last()["type"], self.last()["seriesLink"], self.last()["episodesToKeep"]),
                         ("ENABLE_SERIES_TAG", "S1", 3))

    def test_series_tag_list_request(self):
        self.handler.send_series_tag_list(TID)
        self.assertEqual(self.last()["type"], "SERIES_TAG_LIST")

    def test_keep_alive_pings_every_terminal(self):
        fetchtv = MagicMock()
        fetchtv.account.terminals = {"a": 1, "b": 2}
        handler = FetchTvMessageHandler("test", fetchtv)
        handler.send_message = self.sent.append
        handler.keep_alive()
        self.assertEqual([m["to"] for m in self.sent], ["a", "b"])
        fetchtv.account = None
        handler.keep_alive()
        self.assertEqual(len(self.sent), 2)

    def test_callbacks_only_log(self):
        self.handler.on_open()
        self.handler.on_error("boom")

    def test_a_reconnect_asks_each_box_for_its_state(self):
        fetchtv = MagicMock()
        fetchtv.account.terminals = {"a": 1, "b": 2}
        handler = FetchTvMessageHandler("test", fetchtv)
        handler.send_message = self.sent.append
        handler.on_open()
        self.assertEqual(self.sent, [], "the first connection asks nothing")
        with self.assertLogs("pyfetchtv.api.fetchtv_messages", "INFO"):
            handler.on_open()
        self.assertEqual([(m["to"], m["message"]["type"]) for m in self.sent],
                         [("a", "ARE_YOU_ALIVE"), ("a", "FUTURE_RECORDINGS_LIST"),
                          ("b", "ARE_YOU_ALIVE"), ("b", "FUTURE_RECORDINGS_LIST")])
        fetchtv.account = None
        handler.on_open()
        self.assertEqual(len(self.sent), 4, "no account: nothing to ask")


class ReceiveTests(unittest.TestCase):
    def setUp(self):
        self.fetchtv = MagicMock()
        self.box = MagicMock()
        self.box.process_message_events.side_effect = lambda message: [self.box.process_message(message)]
        self.fetchtv.get_box.return_value = self.box
        self.handler = FetchTvMessageHandler("test", self.fetchtv)
        self.handler.send_message = MagicMock()

    def receive(self, message):
        self.handler.on_message(message if isinstance(message, str) else json.dumps(message))

    def test_message_is_processed_recorded_and_published(self):
        self.receive(envelope("PAUSED"))
        self.box.process_message.assert_called_once()
        self.fetchtv.publish_to_subscribers.assert_called_once_with(self.box.process_message.return_value)
        self.assertEqual(self.handler.messages, [self.box.process_message.return_value])
        self.assertIsNotNone(self.handler.last_received)

    def test_every_event_from_one_message_is_recorded_and_published_in_order(self):
        events = [_event('added'), _event('cancelled'), _event('list')]
        self.box.process_message_events.side_effect = None
        self.box.process_message_events.return_value = events
        self.receive(envelope("SERIES_TAG_LIST", []))
        self.assertEqual([c.args[0] for c in self.fetchtv.publish_to_subscribers.call_args_list], events)
        self.assertEqual(self.handler.messages, events)
        self.assertEqual([e.sequence for e in events], [1, 2, 3])

    def test_the_newest_messages_are_kept_numbered_in_order(self):
        for i in range(fetchtv_messages.KEPT_MESSAGES + 5):
            self.box.process_message.return_value = _event(i)
            self.receive(envelope("PAUSED"))
        kept = self.handler.messages
        self.assertEqual(len(kept), fetchtv_messages.KEPT_MESSAGES)
        self.assertEqual([m.message for m in kept], list(range(5, fetchtv_messages.KEPT_MESSAGES + 5)))
        self.assertEqual([m.sequence for m in kept], list(range(6, fetchtv_messages.KEPT_MESSAGES + 6)))

    def test_messages_returns_a_copy(self):
        self.receive(envelope("PAUSED"))
        self.handler.messages.clear()
        self.assertEqual(len(self.handler.messages), 1)

    def test_i_am_alive_registers_the_box(self):
        data = {"sysInfo": {}}
        self.receive(envelope("I_AM_ALIVE", data))
        self.fetchtv.set_box.assert_called_once_with(TID, data)

    def test_pong_from_an_unknown_box_asks_if_it_is_alive(self):
        self.fetchtv.get_box.return_value = None
        self.receive(envelope("PONG"))
        self.assertEqual(self.handler.send_message.call_args.args[0]["message"]["type"], "ARE_YOU_ALIVE")
        self.fetchtv.publish_to_subscribers.assert_not_called()

    def asked_if_alive(self):
        return [c.args[0]["message"]["type"] for c in self.handler.send_message.call_args_list].count("ARE_YOU_ALIVE")

    def test_a_known_box_answering_again_after_a_silence_is_asked_for_its_state(self):
        # it restarted: what is held about it (standby, recordings) may be stale
        now = [1000.0]
        self.handler._clock = lambda: now[0]
        self.receive(envelope("PONG"))
        now[0] += self.handler.silent_after_sec  # pings answered on time: nothing to ask
        self.receive(envelope("PONG"))
        self.assertEqual(self.asked_if_alive(), 0)
        now[0] += self.handler.silent_after_sec + 1  # silent for longer: it has been away
        self.receive(envelope("PONG"))
        self.assertEqual(self.asked_if_alive(), 1)
        now[0] += 30
        self.receive(envelope("PONG"))
        self.assertEqual(self.asked_if_alive(), 1, "asked once, not at every answer")

    def test_the_silence_is_counted_for_each_box(self):
        now = [1000.0]
        self.handler._clock = lambda: now[0]
        self.receive(envelope("PONG"))
        now[0] += self.handler.silent_after_sec + 1
        self.receive({**envelope("PONG"), "sender": "another|box"})
        self.assertEqual(self.asked_if_alive(), 0, "a box first heard now has not been away")

    def test_only_a_pong_after_a_silence_asks(self):
        now = [1000.0]
        self.handler._clock = lambda: now[0]
        self.receive(envelope("PAUSED"))
        now[0] += self.handler.silent_after_sec + 1
        self.receive(envelope("NOW_PLAYING"))
        self.assertEqual(self.asked_if_alive(), 0, "a box restarting sends NOW_PLAYING before it answers anything")
        now[0] += 30
        self.receive(envelope("PONG"))
        self.assertEqual(self.asked_if_alive(), 1, "its first PONG after that asks, though NOW_PLAYING came between")

    def test_the_silence_allowed_follows_the_ping_interval(self):
        self.assertEqual(FetchTvMessageHandler("test", MagicMock(), ping_sec=30).silent_after_sec, 75)

    def test_message_from_an_unknown_box_is_ignored(self):
        self.fetchtv.get_box.return_value = None
        self.receive(envelope("PAUSED"))
        self.handler.send_message.assert_not_called()
        self.fetchtv.publish_to_subscribers.assert_not_called()

    def test_empty_message_frames_count_as_traffic_without_publishing(self):
        frame = {"sender": "other-client", "message": {"frag": "MESSAGE", "description": "", "data": []}}
        with self.assertNoLogs(fetchtv_messages.logger, "WARNING"):
            for _ in range(3):
                self.receive(frame)
        self.assertIsNotNone(self.handler.last_received)
        self.assertEqual(self.handler.messages, [])
        self.fetchtv.get_box.assert_not_called()
        self.fetchtv.publish_to_subscribers.assert_not_called()
        self.handler.send_message.assert_not_called()

    def test_unexpected_message_frames_still_warn(self):
        for content in (
            {"frag": "MESSAGE", "description": "", "data": [1]},
            {"frag": "MESSAGE", "description": "notice", "data": []},
            {"frag": "MESSAGE", "description": ""},
            {"frag": "MESSAGE", "description": "", "data": [], "extra": True},
        ):
            with self.subTest(content=content), self.assertLogs(fetchtv_messages.logger, "WARNING") as logs:
                self.receive({"sender": TID, "message": content})
                self.assertIn("unknown message", logs.output[0])
        self.fetchtv.publish_to_subscribers.assert_not_called()

    def test_typed_message_with_empty_data_is_processed(self):
        self.receive(envelope("PAUSED", [], frag="MESSAGE", description=""))
        self.box.process_message_events.assert_called_once()
        self.fetchtv.publish_to_subscribers.assert_called_once()

    def test_messages_without_a_type(self):
        with self.assertLogs("pyfetchtv.api.fetchtv_messages", "WARNING") as logs:
            self.receive({"sender": TID, "message": {"frag": "SOMETHING"}})
        self.assertIn("unknown message", logs.output[0])
        with self.assertNoLogs("pyfetchtv.api.fetchtv_messages", "WARNING"):
            self.receive({"message": {"frag": "SUBSCRIPTIONS_INITIALISED"}})
        self.fetchtv.publish_to_subscribers.assert_not_called()

    def test_malformed_messages_do_not_raise(self):
        # Previously: json errors, a missing 'frag' or a missing sender raised KeyError/ValueError
        with self.assertLogs("pyfetchtv.api.fetchtv_messages", "WARNING"):
            for bad in ("not json", "[]", "{}", json.dumps({"message": {}}),
                        json.dumps({"message": {"type": "PAUSED"}})):
                self.receive(bad)
        self.fetchtv.publish_to_subscribers.assert_not_called()


def _event(message) -> SubscriberMessage:
    return SubscriberMessage(0, message, MessageType.UNKNOWN, MessageTypeIn.UNKNOWN, TID)


class SendResultTests(unittest.TestCase):
    def test_each_command_says_whether_it_was_sent(self):
        handler = FetchTvMessageHandler("test", MagicMock())
        params = RecordProgramParameters("10", "e1", "p1")
        series = RecordSeriesParameters("S1", "10", "e1", "p1")
        for sent in (True, False):
            handler.send_message = lambda _msg, sent=sent: sent
            for call in (lambda: handler.send_ping(TID), lambda: handler.send_is_alive(TID),
                         lambda: handler.send_remote_key(TID, RemoteKey.Stop), lambda: handler.send_keycode(TID, "a"),
                         lambda: handler.play_channel(TID, "10"), lambda: handler.send_media_state(TID),
                         lambda: handler.send_future_recordings(TID), lambda: handler.send_series_tag_list(TID),
                         lambda: handler.send_delete_recordings(TID, [1]),
                         lambda: handler.record_program(TID, params), lambda: handler.cancel_recording(TID, "p1"),
                         lambda: handler.record_series(TID, series), lambda: handler.cancel_series(TID, "p1", "S1")):
                self.assertIs(call(), sent)
