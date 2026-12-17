import unittest
from unittest.mock import MagicMock

from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_box import FetchTvBox
from pyfetchtv.api.fetchtv_box_interface import RecordProgramParameters, RecordSeriesParameters
from pyfetchtv.tests import fixtures
from pyfetchtv.tests.fixtures import envelope, recording_json, series_json


def update(*events, active=None):
    return envelope("RECORDINGS_UPDATE", {"recordingUpdates": list(events), "activeRecordings": active or []})


class ProcessMessageTests(unittest.TestCase):
    def setUp(self):
        self.handler = MagicMock()
        self.box = FetchTvBox(self.handler, fixtures.box_json())

    def process(self, message):
        return self.box.process_message(message)

    def test_unknown_type_is_skipped_without_error(self):
        result = self.process(envelope("SOMETHING_NEW"))
        self.assertEqual(result.group, MessageType.UNKNOWN)
        self.assertEqual(result.command, MessageTypeIn.UNKNOWN)
        self.assertEqual(result.terminal_id, fixtures.TERMINAL_ID)

    def test_known_type_without_special_handling(self):
        result = self.process(envelope("PONG"))
        self.assertEqual((result.group, result.command), (MessageType.UNKNOWN, MessageTypeIn.PONG))

    def test_i_am_alive(self):
        result = self.process(envelope("I_AM_ALIVE"))
        self.assertEqual((result.group, result.command), (MessageType.BOX, MessageTypeIn.BOX_FOUND))

    def test_media_state_and_now_playing(self):
        playing = {"currentPlaybackMedia": {"channelId": "11", "mediaTitle": "Movie", "playBackState": "PLAYING"}}
        result = self.process(envelope("MEDIA_STATE", playing))
        self.assertEqual((result.group, result.command), (MessageType.STATE, MessageTypeIn.MEDIA_STATE))
        self.assertEqual(self.box.state.channel_id, "11")
        self.assertEqual(result.message["media_title"], "Movie")
        result = self.process(envelope("NOW_PLAYING", playing))
        self.assertEqual(result.command, MessageTypeIn.PLAYING)

    def test_pause_and_unpause(self):
        result = self.process(envelope("PAUSED"))
        self.assertEqual(result.message["play_state"], "PAUSED")
        result = self.process(envelope("UNPAUSED"))
        self.assertEqual((result.command, result.message["play_state"]), (MessageTypeIn.PLAYING, "PLAYING"))

    def test_future_recordings_list(self):
        result = self.process(envelope("FUTURE_RECORDINGS_LIST", [recording_json(5), recording_json(6)]))
        self.assertEqual(result.group, MessageType.FUTURE_RECORDINGS)
        self.assertEqual(set(self.box.recordings.future), {5, 6})
        self.assertEqual(len(result.message), 2)

    def test_pending_delete(self):
        result = self.process(envelope("PENDING_DELETE_RECORDINGS_BY_ID_SUCCESS", {"recordingsIds": [2, 99]}))
        self.assertEqual((result.group, result.command), (MessageType.RECORDINGS, MessageTypeIn.RECORDINGS_DELETE))
        self.assertEqual([r["id"] for r in result.message], [2])

    def test_series_set_and_cancel(self):
        result = self.process(update({"eventName": "SERIES_TAG_SET", "seriesTag": series_json("S2")}))
        self.assertEqual((result.group, result.command), (MessageType.SERIES, MessageTypeIn.SERIES_ADDED))
        self.assertEqual([s.series_link for s in self.box.recordings.series], ["S1", "S2"])
        result = self.process(update({"eventName": "SERIES_TAG_CANCELLED", "seriesTag": {"id": "S1"}}))
        self.assertEqual((result.group, result.command), (MessageType.SERIES, MessageTypeIn.SERIES_CANCELLED))
        self.assertEqual(result.message["id"], "S1")
        self.assertEqual([s.series_link for s in self.box.recordings.series], ["S2"])

    def test_cancelling_an_unknown_series_does_not_raise(self):
        with self.assertLogs("pyfetchtv.api.fetchtv_box", "WARNING"):
            result = self.process(update({"eventName": "SERIES_TAG_CANCELLED", "seriesTag": {"id": "nope"}}))
        self.assertEqual(result.group, MessageType.UNKNOWN)
        self.assertEqual(len(self.box.recordings.series), 1)

    def test_empty_recording_update_does_not_raise(self):
        for message in (update(), envelope("RECORDINGS_UPDATE", {})):
            with self.assertLogs("pyfetchtv.api.fetchtv_box", "WARNING"):
                self.assertEqual(self.process(message).group, MessageType.UNKNOWN)

    def test_recording_lifecycle(self):
        rec = recording_json(10, 20, "New")
        result = self.process(update({"eventName": "RECORD_PROGRAM_SUCCESS", "recording": rec}, active=[10]))
        self.assertEqual((result.group, result.command), (MessageType.RECORDING, MessageTypeIn.RECORD_PROGRAM_SUCCESS))
        self.assertIn(10, self.box.recordings.items)
        self.assertIn(10, self.box.recordings.future)
        self.assertEqual(self.box.recordings.active, [10])

        result = self.process(update({"eventName": "RECORD_PROGRAM_START", "recording": rec}))
        self.assertEqual(result.command, MessageTypeIn.RECORD_PROGRAM_START)
        self.assertIn(10, self.box.recordings.future)

        result = self.process(update({"eventName": "RECORD_PROGRAM_STOP", "recording": rec}))
        self.assertEqual(result.command, MessageTypeIn.RECORD_PROGRAM_STOP)
        self.assertNotIn(10, self.box.recordings.future)

    def test_stop_or_cancel_of_a_recording_not_in_future_does_not_raise(self):
        # Previously a KeyError (the recording was never in the future list)
        rec = recording_json(77)
        for event in ("RECORD_PROGRAM_STOP", "RECORD_PROGRAM_CANCEL"):
            with self.subTest(event=event):
                result = self.process(update({"eventName": event, "recording": rec}))
                self.assertEqual(result.command, MessageTypeIn[event])

    def test_other_recording_event_keeps_generic_command(self):
        result = self.process(update({"eventName": "RECORDING_CHANGED", "recording": recording_json(2)}))
        self.assertEqual((result.group, result.command), (MessageType.RECORDING, MessageTypeIn.RECORDINGS_UPDATE))

    def test_current_program(self):
        self.handler.fetchtv.get_program.return_value = "program"
        self.assertEqual(self.box.get_current_program(), "program")
        self.assertEqual(self.handler.fetchtv.get_program.call_args.args[0].id, "10")
        self.box.state.set_value("channelId", "unknown")
        self.assertIsNone(self.box.get_current_program())


class CommandTests(unittest.TestCase):
    """Each command is delegated to the message handler with the box's terminal id"""

    def setUp(self):
        self.handler = MagicMock()
        self.box = FetchTvBox(self.handler, fixtures.box_json())
        self.tid = fixtures.TERMINAL_ID

    def test_simple_commands(self):
        self.box.send_key(RemoteKey.Stop)
        self.handler.send_remote_key.assert_called_with(self.tid, RemoteKey.Stop)
        self.box.ping()
        self.handler.send_ping.assert_called_with(self.tid)
        self.box.is_alive()
        self.handler.send_is_alive.assert_called_with(self.tid)
        self.box.update_media_state()
        self.handler.send_media_state.assert_called_with(self.tid)
        self.box.play_channel("10")
        self.handler.play_channel.assert_called_with(self.tid, "10")
        self.box.cancel_recording("p1")
        self.handler.cancel_recording.assert_called_with(self.tid, "p1")
        self.box.delete_recordings([1, 2])
        self.handler.send_delete_recordings.assert_called_with(self.tid, [1, 2])
        self.box.cancel_series("p1", "S1")
        self.handler.cancel_series.assert_called_with(self.tid, "p1", "S1")

    def test_record_channel_plays_then_records(self):
        self.box.record_channel("10")
        self.handler.play_channel.assert_called_with(self.tid, "10")
        self.handler.send_remote_key.assert_called_with(self.tid, RemoteKey.Record)

    def test_record_program_and_series(self):
        program = RecordProgramParameters("10", "p1", "e1")
        self.box.record_program(program)
        self.handler.record_program.assert_called_with(self.tid, program)
        series = RecordSeriesParameters("S1", "10", "p1", "e1")
        self.box.record_series(series)
        self.handler.record_series.assert_called_with(self.tid, series)
