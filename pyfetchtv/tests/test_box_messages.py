import threading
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

    def test_data_of_other_known_types_is_passed_on(self):
        result = self.process(envelope("RECORD_PROGRAM_FAILURE", {"programId": 5, "reason": "x"}))
        self.assertEqual((result.command, result.message), (MessageTypeIn.RECORD_PROGRAM_FAILURE,
                                                            {"programId": 5, "reason": "x"}))
        self.assertEqual(self.process(envelope("PONG", ["not", "a", "dict"])).message, {})

    def test_i_am_alive(self):
        result = self.process(envelope("I_AM_ALIVE", fixtures.box_json()))
        self.assertEqual((result.group, result.command), (MessageType.BOX, MessageTypeIn.BOX_FOUND))
        self.assertEqual(result.message, {})

    def test_media_state_and_now_playing(self):
        playing = {"currentPlaybackMedia": {"channelId": "11", "mediaTitle": "Movie", "playBackState": "PLAYING"}}
        result = self.process(envelope("MEDIA_STATE", playing))
        self.assertEqual((result.group, result.command), (MessageType.STATE, MessageTypeIn.MEDIA_STATE))
        self.assertEqual(self.box.state.channel_id, "11")
        self.assertEqual(result.message["media_title"], "Movie")
        result = self.process(envelope("NOW_PLAYING", playing))
        self.assertEqual(result.command, MessageTypeIn.PLAYING)

    def test_rewind_and_unknown_states_do_not_break_box_or_events(self):
        for raw, expected in (("REWIND", "REWIND"), ("NEW_MODE", "UNKNOWN"), (None, "UNKNOWN"), ("LIVE", "LIVE")):
            with self.subTest(raw=raw):
                media = {"playbackType": "DVB", "channelId": "11", "playBackState": raw}
                result = self.process(envelope("MEDIA_STATE", {"currentPlaybackMedia": media}))
                self.assertEqual(result.message["play_state"], expected)
                self.assertEqual(self.box.to_dict()["state"]["play_state"], expected)
                self.assertEqual(self.box.state.channel_id, "11")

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

    def test_a_recording_update_without_an_id_is_passed_on_but_not_kept(self):
        before = dict(self.box.recordings.items)
        for rec in (recording_json(None, 20, "Null id"), {k: v for k, v in recording_json().items() if k != "id"}):
            with self.assertLogs("pyfetchtv.api.fetchtv_box", "WARNING"):
                result = self.process(update({"eventName": "RECORD_PROGRAM_SUCCESS", "recording": rec}))
            self.assertEqual(result.group, MessageType.RECORDING)
        self.assertEqual(self.box.recordings.items, before)
        self.assertNotIn(None, self.box.recordings.future)
        self.assertNotIn(0, self.box.recordings.future)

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


def tag_list(*series_ids, **names):
    return envelope("SERIES_TAG_LIST", [series_json(sid, names.get(sid, "Series")) for sid in series_ids])


class SeriesTagListTests(unittest.TestCase):
    """The box confirms series changes with SERIES_TAG_LIST, the full list of series tags"""

    def setUp(self):
        self.box = FetchTvBox(MagicMock(), fixtures.box_json())  # starts with series S1

    def events(self, message):
        return [(e.group, e.command, e.message) for e in self.box.process_message_events(message)]

    def series_ids(self):
        return [s.series_link for s in self.box.recordings.series]

    def test_added_and_cancelled_series_are_reported_then_the_list(self):
        events = self.box.process_message_events(tag_list("S2", "S3"))
        self.assertEqual([(e.group, e.command) for e in events],
                         [(MessageType.SERIES, MessageTypeIn.SERIES_ADDED),
                          (MessageType.SERIES, MessageTypeIn.SERIES_ADDED),
                          (MessageType.SERIES, MessageTypeIn.SERIES_CANCELLED),
                          (MessageType.SERIES, MessageTypeIn.SERIES_TAG_LIST)])
        self.assertEqual([e.message["id"] for e in events[:3]], ["S2", "S3", "S1"])
        self.assertEqual([s["id"] for s in events[-1].message], ["S2", "S3"])
        self.assertTrue(all(e.terminal_id == fixtures.TERMINAL_ID for e in events))
        self.assertEqual(self.series_ids(), ["S2", "S3"])

    def test_process_message_returns_the_list(self):
        result = self.box.process_message(tag_list("S1", "S2"))
        self.assertEqual((result.group, result.command), (MessageType.SERIES, MessageTypeIn.SERIES_TAG_LIST))
        self.assertEqual(self.series_ids(), ["S1", "S2"])

    def test_unchanged_list_reports_only_the_list_and_updates_details(self):
        events = self.events(tag_list("S1", S1="Renamed"))
        self.assertEqual([e[1] for e in events], [MessageTypeIn.SERIES_TAG_LIST])
        self.assertEqual(self.box.recordings.series[0].name, "Renamed")

    def test_empty_list_cancels_every_series(self):
        events = self.events(envelope("SERIES_TAG_LIST", []))
        self.assertEqual([e[1] for e in events], [MessageTypeIn.SERIES_CANCELLED, MessageTypeIn.SERIES_TAG_LIST])
        self.assertEqual(self.series_ids(), [])

    def test_list_wrapped_in_an_object_is_accepted(self):
        for key in ("seriesTagList", "seriesTags", "series"):
            with self.subTest(key=key):
                self.box.process_message(envelope("SERIES_TAG_LIST", {key: [series_json("S9")]}))
                self.assertEqual(self.series_ids(), ["S9"])

    def test_unrecognised_shape_is_logged_and_leaves_series_alone(self):
        for data in ({"other": 1}, "text", None):
            with self.subTest(data=data), self.assertLogs("pyfetchtv.api.fetchtv_box", "WARNING"):
                events = self.events(envelope("SERIES_TAG_LIST", data))
                self.assertEqual([(e[0], e[1]) for e in events], [(MessageType.UNKNOWN, MessageTypeIn.SERIES_TAG_LIST)])
                self.assertEqual(self.series_ids(), ["S1"])

    def test_tags_without_an_id_are_skipped(self):
        with self.assertLogs("pyfetchtv.api.fetchtv_box", "WARNING"):
            self.box.process_message(envelope("SERIES_TAG_LIST", [series_json("S1"), {"name": "x"}, "junk"]))
        self.assertEqual(self.series_ids(), ["S1"])

    def test_series_list_object_stays_the_same(self):
        series = self.box.recordings.series
        self.box.process_message(tag_list("S2"))
        self.assertIs(self.box.recordings.series, series)
        self.assertEqual([s.series_link for s in series], ["S2"])

    def test_series_set_then_list_reports_the_addition_once(self):
        set_s2 = update({"eventName": "SERIES_TAG_SET", "seriesTag": series_json("S2")})
        self.box.process_message(set_s2)
        self.box.process_message(set_s2)  # repeated: not a duplicate
        self.assertEqual(self.series_ids(), ["S1", "S2"])
        events = self.events(tag_list("S1", "S2"))
        self.assertEqual([e[1] for e in events], [MessageTypeIn.SERIES_TAG_LIST])

    def test_other_messages_produce_one_event(self):
        events = self.box.process_message_events(envelope("PAUSED"))
        self.assertEqual([e.command for e in events], [MessageTypeIn.PAUSED])


def tag_event(event, series_id, name="Series"):
    return {"eventName": event, "sequenceIndex": 1, "status": "sent", "updateAttempts": 0, "updateTime": 1,
            "seriesTag": series_json(series_id, name)}


def rec_event(event, rec_id, **extra):
    return {"eventName": event, "sequenceIndex": 1, "status": "sent", "updateAttempts": 0, "updateTime": 1,
            "recording": recording_json(rec_id, **extra)}


class RecordingsUpdateBatchTests(unittest.TestCase):
    """RECORDINGS_UPDATE batches shaped like those the box sent when a series was tagged and cancelled"""

    def setUp(self):
        self.box = FetchTvBox(MagicMock(), fixtures.box_json())  # series S1, future recording 3

    def commands(self, message):
        return [e.command for e in self.box.process_message_events(message)]

    def series_ids(self):
        return [s.series_link for s in self.box.recordings.series]

    def test_series_set_in_the_middle_of_a_batch(self):
        # Previously a KeyError: the first update was not SERIES_TAG_SET, and the last had no recording
        batch = update(tag_event("SERIES_TAG_MODIFIED", "S1", "Renamed"), tag_event("SERIES_TAG_SET", "S2"),
                       tag_event("SERIES_TAG_MODIFIED", "S2"), tag_event("SERIES_TAGS_RESCHEDULED", "S2"))
        events = self.box.process_message_events(batch)
        self.assertEqual([e.command for e in events],
                         [MessageTypeIn.RECORDINGS_UPDATE, MessageTypeIn.SERIES_ADDED,
                          MessageTypeIn.RECORDINGS_UPDATE, MessageTypeIn.RECORDINGS_UPDATE])
        self.assertTrue(all(e.group == MessageType.SERIES for e in events))
        self.assertEqual(events[1].message["id"], "S2")
        self.assertEqual(self.series_ids(), ["S1", "S2"])
        self.assertEqual(self.box.recordings.series[0].name, "Renamed")

    def test_modified_unknown_series_is_not_added(self):
        self.commands(update(tag_event("SERIES_TAG_MODIFIED", "S9")))
        self.assertEqual(self.series_ids(), ["S1"])

    def test_booking_batch_keeps_the_latest_recording(self):
        batch = update(rec_event("RECORD_PROGRAM_SUCCESS", 10, name="Old"),
                       rec_event("RECORDING_START_END_ADJUSTED", 10, name="Adjusted"),
                       rec_event("RECORDING_LAG_TIME_MODIFIED", 10, name="Latest"))
        self.assertEqual(self.commands(batch), [MessageTypeIn.RECORD_PROGRAM_SUCCESS,
                                                MessageTypeIn.RECORDINGS_UPDATE, MessageTypeIn.RECORDINGS_UPDATE])
        self.assertEqual(self.box.recordings.future[10].name, "Latest")
        self.assertEqual(self.box.recordings.items[10].name, "Latest")

    def test_adjustment_of_a_past_recording_does_not_add_it_to_future(self):
        self.commands(update(rec_event("RECORDING_START_END_ADJUSTED", 1)))
        self.assertNotIn(1, self.box.recordings.future)

    def test_cancel_episode_and_series_in_one_batch(self):
        # Previously a KeyError: the last update was a series tag, and the episode stayed in future
        self.commands(update(rec_event("RECORD_PROGRAM_SUCCESS", 10)))
        batch = update(dict(rec_event("RECORD_PROGRAM_CANCEL", 10), silentNotification=True),
                       tag_event("SERIES_TAG_CANCELLED", "S1"))
        events = self.box.process_message_events(batch)
        self.assertEqual([(e.group, e.command) for e in events],
                         [(MessageType.RECORDING, MessageTypeIn.RECORD_PROGRAM_CANCEL),
                          (MessageType.SERIES, MessageTypeIn.SERIES_CANCELLED)])
        self.assertNotIn(10, self.box.recordings.future)
        self.assertEqual(self.series_ids(), [])

    def test_process_message_returns_the_last_event(self):
        batch = update(rec_event("RECORD_PROGRAM_CANCEL", 3), tag_event("SERIES_TAG_CANCELLED", "S1"))
        self.assertEqual(self.box.process_message(batch).command, MessageTypeIn.SERIES_CANCELLED)

    def test_update_without_series_or_recording_is_skipped(self):
        with self.assertLogs("pyfetchtv.api.fetchtv_box", "WARNING"):
            events = self.box.process_message_events(update({"eventName": "SOMETHING"}))
        self.assertEqual([(e.group, e.command) for e in events],
                         [(MessageType.UNKNOWN, MessageTypeIn.RECORDINGS_UPDATE)])
        with self.assertLogs("pyfetchtv.api.fetchtv_box", "WARNING"):
            events = self.box.process_message_events(update({"eventName": "X"}, rec_event("RECORD_PROGRAM_START", 3)))
        self.assertEqual([e.command for e in events], [MessageTypeIn.RECORD_PROGRAM_START])

    def test_active_recordings_are_set_once_per_batch(self):
        self.commands(update(tag_event("SERIES_TAG_MODIFIED", "S1"), active=[3]))
        self.assertEqual(self.box.recordings.active, [3])


class RefreshTests(unittest.TestCase):
    """refresh_future_recordings/refresh_series send a request and wait for the box's reply"""

    def setUp(self):
        self.handler = MagicMock()
        self.box = FetchTvBox(self.handler, fixtures.box_json())

    def reply_later(self, message):
        def send(_terminal_id):
            threading.Timer(0.05, self.box.process_message_events, args=(message,)).start()
        return send

    def test_refresh_future_recordings_waits_for_the_list(self):
        self.handler.send_future_recordings.side_effect = self.reply_later(
            envelope("FUTURE_RECORDINGS_LIST", [recording_json(42)]))
        self.assertTrue(self.box.refresh_future_recordings(timeout=5))
        self.handler.send_future_recordings.assert_called_once_with(fixtures.TERMINAL_ID)
        self.assertEqual(list(self.box.recordings.future), [42])

    def test_refresh_series_waits_for_the_list(self):
        self.handler.send_series_tag_list.side_effect = self.reply_later(tag_list("S7"))
        self.assertTrue(self.box.refresh_series(timeout=5))
        self.assertEqual([s.series_link for s in self.box.recordings.series], ["S7"])

    def test_refresh_times_out_without_a_reply(self):
        self.assertFalse(self.box.refresh_future_recordings(timeout=0.05))

    def test_an_earlier_list_does_not_count_as_the_reply(self):
        self.box.process_message_events(envelope("FUTURE_RECORDINGS_LIST", []))
        self.assertFalse(self.box.refresh_future_recordings(timeout=0.05))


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


def box_state(items=(), future=(), active=(), series=(), **extra):
    """The box's whole state (I_AM_ALIVE data) with these recordings, scheduled recordings and series"""
    json = fixtures.box_json()
    json.update(recordings=list(items), currentFutureRecordings=list(future), activeRecordings=list(active),
                seriesTagList=list(series), **extra)
    return json


class BoxStateTests(unittest.TestCase):
    """I_AM_ALIVE, which the box sends after a reconnect: taken in place, with what changed reported as events"""

    def setUp(self):
        self.box = FetchTvBox(MagicMock(), box_state(
            items=[recording_json(1, 7), recording_json(2, 8), recording_json(3, 9, "Running")],
            future=[recording_json(3, 9, "Running"), recording_json(4, 10, "Later"), recording_json(8, 14, "Soon")],
            active=[3], series=[series_json("S1")]))

    def refresh(self, state):
        return self.box.process_message_events(envelope("I_AM_ALIVE", state))

    def test_the_same_state_reports_only_that_the_box_was_found(self):
        events = self.refresh(box_state(
            items=[recording_json(1, 7), recording_json(2, 8), recording_json(3, 9, "Running")],
            future=[recording_json(3, 9, "Running"), recording_json(4, 10, "Later"), recording_json(8, 14, "Soon")],
            active=["3"], series=[series_json("S1")]))
        self.assertEqual([(e.group, e.command) for e in events], [(MessageType.BOX, MessageTypeIn.BOX_FOUND)])

    def test_the_state_is_taken_in_place(self):
        recordings = self.box.recordings
        items, future, active, series = recordings.items, recordings.future, recordings.active, recordings.series
        channels = self.box.dvb_channels
        state = box_state(items=[recording_json(5, 11)], future=[recording_json(6, 12)], active=[6],
                          series=[series_json("S2")])
        state["sysInfo"]["label"] = "Bedroom"
        state["dvbChannels"] = [fixtures.channel_json("12", 502, "Nine")]
        self.refresh(state)
        self.assertIs(self.box.recordings, recordings)
        self.assertIs(recordings.items, items)
        self.assertIs(recordings.future, future)
        self.assertIs(recordings.active, active)
        self.assertIs(recordings.series, series)
        self.assertIs(self.box.dvb_channels, channels)
        self.assertEqual((list(items), list(future), active, [s.series_link for s in series]), ([5], [6], [6], ["S2"]))
        self.assertEqual((self.box.label, list(channels)), ("Bedroom", ["12"]))

    def test_what_changed_while_away_is_reported_as_the_box_would_have(self):
        events = self.refresh(box_state(
            items=[recording_json(1, 7, pendingDelete=True),  # 2 deleted, 1 waiting to be deleted
                   recording_json(3, 9, "Running"),  # 3 stopped
                   recording_json(8, 14, "Soon"),  # 8 started and ended while away
                   recording_json(7, 13, "Whole")],  # 7 recorded entirely while away
            future=[recording_json(5, 11, "Booked"), recording_json(6, 12, "Started")],  # 4 cancelled
            active=[6], series=[series_json("S2")]))
        self.assertEqual([(e.command, _ids(e.message)) for e in events], [
            (MessageTypeIn.RECORDINGS_DELETE, [1, 2]),
            (MessageTypeIn.RECORD_PROGRAM_STOP, 3),
            (MessageTypeIn.RECORD_PROGRAM_CANCEL, 4),
            (MessageTypeIn.RECORD_PROGRAM_STOP, 8),
            (MessageTypeIn.RECORD_PROGRAM_SUCCESS, 5),
            (MessageTypeIn.RECORD_PROGRAM_SUCCESS, 6),
            (MessageTypeIn.RECORD_PROGRAM_START, 6),
            (MessageTypeIn.RECORDINGS_UPDATE, 7),
            (MessageTypeIn.SERIES_ADDED, "S2"),
            (MessageTypeIn.SERIES_CANCELLED, "S1"),
            (MessageTypeIn.BOX_FOUND, None),
        ])
        self.assertEqual([e.group for e in events[:8]], [MessageType.RECORDINGS] + [MessageType.RECORDING] * 7)
        stop = events[1].message
        self.assertEqual((stop["name"], stop["program_id"]), ("Running", 99))

    def test_a_running_recording_unknown_to_the_lists_is_reported_by_id(self):
        events = self.refresh(box_state(active=[42]))
        start = next(e for e in events if e.command == MessageTypeIn.RECORD_PROGRAM_START)
        self.assertEqual(start.message, {"id": 42})

    def test_process_message_returns_box_found(self):
        result = self.box.process_message(envelope("I_AM_ALIVE", box_state()))
        self.assertEqual(result.command, MessageTypeIn.BOX_FOUND)


class CommandResultTests(unittest.TestCase):
    def test_commands_say_whether_they_were_sent(self):
        handler = MagicMock()
        box = FetchTvBox(handler, fixtures.box_json())
        params = RecordProgramParameters("10", "e1", "p1")
        series = RecordSeriesParameters("S1", "10", "e1", "p1")
        calls = [(box.record_program, (params,)), (box.cancel_recording, ("p1",)),
                 (box.delete_recordings, ([1],)), (box.record_series, (series,)),
                 (box.cancel_series, ("p1", "S1")), (box.play_channel, ("10",)), (box.send_key, (RemoteKey.Record,))]
        for sent in (True, False):
            handler.reset_mock(return_value=True)
            for name in ("record_program", "cancel_recording", "send_delete_recordings", "record_series",
                         "cancel_series", "play_channel", "send_remote_key"):
                getattr(handler, name).return_value = sent
            for call, args in calls:
                self.assertIs(call(*args), sent, call.__name__)
            self.assertIs(box.record_channel("10"), sent)


def _ids(message):
    if isinstance(message, list):
        return [item["id"] for item in message]
    return message.get("id") or message.get("series_link") or None
