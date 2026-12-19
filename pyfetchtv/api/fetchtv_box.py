import logging
import threading
from collections import Counter
from datetime import datetime
from typing import Optional, List

from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_box_interface import FetchTvBoxInterface, RecordSeriesParameters, RecordProgramParameters
from pyfetchtv.api.fetchtv_interface import SubscriberMessage
from pyfetchtv.api.fetchtv_messages_interface import FetchTvMessagesInterface
from pyfetchtv.api.json_objects.epg import Program
from pyfetchtv.api.json_objects.recording import Recording
from pyfetchtv.api.json_objects.series import Series
from pyfetchtv.api.json_objects.set_top_box import State
from pyfetchtv.api.const.message_types import MessageTypeIn, MessageType

logger = logging.getLogger(__name__)


class FetchTvBox(FetchTvBoxInterface):

    def send_key(self, key: RemoteKey):
        return self.__msg_handler.send_remote_key(self.terminal_id, key)

    def __init__(self, msg_handler: FetchTvMessagesInterface, json):
        super().__init__(json)
        self.__msg_handler = msg_handler
        self.__received = Counter()  # message type name -> number processed
        self.__received_changed = threading.Condition()

    def refresh_future_recordings(self, timeout: float = 20.0) -> bool:
        """
        Ask the box for its scheduled recordings and wait until the list has been received.
        Do not call this from a subscriber callback thread that the reply depends on.
        :return: True if the list arrived within timeout seconds
        """
        return self.__request_and_wait(MessageTypeIn.FUTURE_RECORDINGS_LIST,
                                       self.__msg_handler.send_future_recordings, timeout)

    def refresh_series(self, timeout: float = 20.0) -> bool:
        """
        Ask the box for its series tags and wait until the list has been received.
        :return: True if the list arrived within timeout seconds
        """
        return self.__request_and_wait(MessageTypeIn.SERIES_TAG_LIST,
                                       self.__msg_handler.send_series_tag_list, timeout)

    def __request_and_wait(self, reply: MessageTypeIn, send, timeout: float) -> bool:
        with self.__received_changed:
            before = self.__received[reply.name]
            send(self.terminal_id)
            return self.__received_changed.wait_for(lambda: self.__received[reply.name] > before, timeout)

    def ping(self):
        return self.__msg_handler.send_ping(self.terminal_id)

    def is_alive(self):
        return self.__msg_handler.send_is_alive(self.terminal_id)

    def process_message(self, message: dict) -> SubscriberMessage:
        return self.process_message_events(message)[-1]

    def process_message_events(self, message: dict) -> List[SubscriberMessage]:
        msg_type = message['message']['type']
        if msg_type == MessageTypeIn.SERIES_TAG_LIST.name:
            events = self.__process_series_tag_list(message['message'].get('data'))
        elif msg_type == MessageTypeIn.RECORDINGS_UPDATE.name:
            events = self.__process_recordings_update(message['message'].get('data') or {})
        elif msg_type == MessageTypeIn.I_AM_ALIVE.name and isinstance(message['message'].get('data'), dict):
            events = self.__process_box_state(message['message']['data'])
        else:
            events = [self.__process_message(message)]
        with self.__received_changed:
            self.__received[msg_type] += 1
            self.__received_changed.notify_all()
        return events

    def __process_message(self, message: dict) -> SubscriberMessage:
        msg_type = message['message']['type']

        if msg_type not in MessageTypeIn.__members__:
            logger.info('FetchTV --> Skipping unknown message %s: %.500s', msg_type, message['message'].get('data'))
            return self.__result({}, MessageTypeIn.UNKNOWN, MessageType.UNKNOWN)

        msg_command = MessageTypeIn[msg_type]
        if msg_command in [MessageTypeIn.NOW_PLAYING, MessageTypeIn.UNPAUSED]:
            msg_command = MessageTypeIn.PLAYING
        data = message['message'].get('data')
        sub_message = data if isinstance(data, dict) else {}  # passed on as-is for types without special handling
        msg_group = MessageType.UNKNOWN

        if msg_type == MessageTypeIn.I_AM_ALIVE.name:
            msg_group = MessageType.BOX
            msg_command = MessageTypeIn.BOX_FOUND
            sub_message = {}  # the whole box state: too large to pass on

        elif msg_type in [MessageTypeIn.MEDIA_STATE.name, MessageTypeIn.NOW_PLAYING.name]:
            self._state = State(message['message']['data']['currentPlaybackMedia'])
            sub_message = self.state.to_dict()
            msg_group = MessageType.STATE

        elif msg_type in [MessageTypeIn.PAUSED.name, MessageTypeIn.UNPAUSED.name]:
            self._state.set_value('playBackState', msg_type)
            sub_message = self.state.to_dict()
            msg_group = MessageType.STATE

        elif msg_type == MessageTypeIn.FUTURE_RECORDINGS_LIST.name:
            self._recordings.set_future(message['message'], 'data')
            sub_message = [rec.to_dict() for rec in self.recordings.future.values()]
            msg_group = MessageType.FUTURE_RECORDINGS

        elif msg_type == MessageTypeIn.PENDING_DELETE_RECORDINGS_BY_ID_SUCCESS.name:
            # Update recordings to delete pending
            recordings_ids = message['message']['data']['recordingsIds']
            msg_command = MessageTypeIn.RECORDINGS_DELETE
            msg_group = MessageType.RECORDINGS
            sub_message = []
            for rec in self._recordings.items.values():
                if rec.id in recordings_ids:
                    sub_message.append(rec.to_dict())

        return self.__result(sub_message, msg_command, msg_group)

    def __result(self, sub_message, msg_command: MessageTypeIn, msg_group: MessageType) -> SubscriberMessage:
        return SubscriberMessage(time=int(datetime.now().timestamp()),
                                 message=sub_message,
                                 msg_command=msg_command,
                                 msg_group=msg_group,
                                 terminal_id=self.terminal_id)

    @staticmethod
    def __series_tags(data) -> Optional[list]:
        """The list of series tags in a SERIES_TAG_LIST message's data, or None if it is not recognised"""
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ('seriesTagList', 'seriesTags', 'series'):
                if isinstance(data.get(key), list):
                    return data[key]
        return None

    def __process_series_tag_list(self, data) -> List[SubscriberMessage]:
        """
        Replace the known series with the box's list, and report each series added or cancelled since the last
        list, followed by the whole list (the box confirms series changes with this, not with RECORDINGS_UPDATE).
        """
        tags = self.__series_tags(data)
        if tags is None:
            summary = list(data) if isinstance(data, dict) else type(data).__name__
            logger.warning(f'FetchTV --> Ignoring SERIES_TAG_LIST in an unrecognised shape: {summary}')
            return [self.__result({}, MessageTypeIn.SERIES_TAG_LIST, MessageType.UNKNOWN)]
        new = {}
        for tag in tags:
            if isinstance(tag, dict) and tag.get('id'):
                new[tag['id']] = Series(tag)
            else:
                logger.warning(f'FetchTV --> Ignoring series tag without an id: {str(tag)[:200]}')
        old = {s.series_link: s for s in self.recordings.series}
        events = [self.__result(s.to_dict(), MessageTypeIn.SERIES_ADDED, MessageType.SERIES)
                  for k, s in new.items() if k not in old]
        events += [self.__result(s.to_dict(), MessageTypeIn.SERIES_CANCELLED, MessageType.SERIES)
                   for k, s in old.items() if k not in new]
        self._recordings.set_series(list(new.values()))
        events.append(self.__result([s.to_dict() for s in new.values()], MessageTypeIn.SERIES_TAG_LIST,
                                    MessageType.SERIES))
        return events

    def __process_box_state(self, data: dict) -> List[SubscriberMessage]:
        """
        The box's whole state (I_AM_ALIVE, which it sends after a reconnect, or after a silence): take it in place,
        and report what changed since the state held, as the events the box would have sent (it sends none for
        what happened while the connection was down), followed by BOX_FOUND.
        """
        before = _Snapshot(self.recordings)
        self.update(data)
        events = self.__changes(before, _Snapshot(self.recordings))
        if events:
            logger.info(f'FetchTV --> {self.terminal_id} state refreshed: {len(events)} changes since the last state')
        return events + [self.__result({}, MessageTypeIn.BOX_FOUND, MessageType.BOX)]

    def __changes(self, old: '_Snapshot', new: '_Snapshot') -> List[SubscriberMessage]:
        """Events for the differences between two snapshots of the recordings and series, in the order the box
        would have sent them"""
        def recording(rec_id) -> dict:
            found = new.items.get(rec_id) or new.future.get(rec_id) or old.items.get(rec_id) or old.future.get(rec_id)
            return found.to_dict() if found is not None else {'id': rec_id}

        def event(rec_id, command: MessageTypeIn) -> SubscriberMessage:
            return self.__result(recording(rec_id), command, MessageType.RECORDING)

        events = []
        deleted = [rec.to_dict() for rec_id, rec in old.items.items()
                   if not rec.pending_delete and (rec_id not in new.items or new.items[rec_id].pending_delete)]
        if deleted:
            events.append(self.__result(deleted, MessageTypeIn.RECORDINGS_DELETE, MessageType.RECORDINGS))
        for rec_id in _in_order(old.active - new.active):  # it was recording: it finished, or was stopped
            events.append(event(rec_id, MessageTypeIn.RECORD_PROGRAM_STOP))
        for rec_id in _in_order(old.future.keys() - new.future.keys() - old.active - new.active):
            # booked, and no longer: it made a file (started and ended in the gap), or was cancelled
            events.append(event(rec_id, MessageTypeIn.RECORD_PROGRAM_STOP if rec_id in new.items
                                else MessageTypeIn.RECORD_PROGRAM_CANCEL))
        for rec_id in _in_order(new.future.keys() - old.future.keys()):
            events.append(event(rec_id, MessageTypeIn.RECORD_PROGRAM_SUCCESS))
        for rec_id in _in_order(new.active - old.active):
            events.append(event(rec_id, MessageTypeIn.RECORD_PROGRAM_START))
        reported = old.future.keys() | new.future.keys() | old.active | new.active
        for rec_id in _in_order(new.items.keys() - old.items.keys() - reported):  # recorded entirely while away
            events.append(event(rec_id, MessageTypeIn.RECORDINGS_UPDATE))
        events += [self.__result(s.to_dict(), MessageTypeIn.SERIES_ADDED, MessageType.SERIES)
                   for link, s in new.series.items() if link not in old.series]
        events += [self.__result(s.to_dict(), MessageTypeIn.SERIES_CANCELLED, MessageType.SERIES)
                   for link, s in old.series.items() if link not in new.series]
        return events

    def __process_recordings_update(self, data: dict) -> List[SubscriberMessage]:
        """
        A RECORDINGS_UPDATE carries a batch of updates, which can mix series tag and recording events
        (for example RECORD_PROGRAM_CANCEL then SERIES_TAG_CANCELLED). Each is applied in order and
        produces one event.
        """
        updates = data.get('recordingUpdates') or []
        if not updates:
            logger.warning('FetchTV --> RECORDINGS_UPDATE without any updates')
            return [self.__result({}, MessageTypeIn.RECORDINGS_UPDATE, MessageType.UNKNOWN)]
        self._recordings.set_active(data.get('activeRecordings', []))
        events = []
        for update in updates:
            if isinstance(update.get('seriesTag'), dict):
                events.append(self.__process_series_update(update['eventName'], update['seriesTag']))
            elif isinstance(update.get('recording'), dict):
                events.append(self.__process_recording_update(update['eventName'], update['recording']))
            else:
                logger.warning(f'FetchTV --> Ignoring recording update {update.get("eventName")} '
                               f'with keys {sorted(update)}')
        return events or [self.__result({}, MessageTypeIn.RECORDINGS_UPDATE, MessageType.UNKNOWN)]

    def __process_series_update(self, event_name: str, tag: dict) -> SubscriberMessage:
        series = Series(tag)
        known = {s.series_link: s for s in self.recordings.series}
        if event_name == 'SERIES_TAG_CANCELLED':
            if series.series_link not in known:
                logger.warning(f'FetchTV --> Cancelled series {series.series_link} is not known')
                return self.__result({}, MessageTypeIn.RECORDINGS_UPDATE, MessageType.UNKNOWN)
            self._recordings.set_series([s for k, s in known.items() if k != series.series_link])
            return self.__result(known[series.series_link].to_dict(), MessageTypeIn.SERIES_CANCELLED,
                                 MessageType.SERIES)
        is_new = series.series_link not in known
        if event_name == 'SERIES_TAG_SET' or not is_new:
            # Add (SERIES_TAG_SET) or refresh (SERIES_TAG_MODIFIED, SERIES_TAGS_RESCHEDULED, ...) in place
            known[series.series_link] = series
            self._recordings.set_series(list(known.values()))
        if event_name == 'SERIES_TAG_SET' and is_new:
            return self.__result(series.to_dict(), MessageTypeIn.SERIES_ADDED, MessageType.SERIES)
        return self.__result(series.to_dict(), MessageTypeIn.RECORDINGS_UPDATE, MessageType.SERIES)

    def __process_recording_update(self, event_name: str, json: dict) -> SubscriberMessage:
        recording = Recording(self, json)
        if json.get('id') is None:
            # the box has sent one: it cannot be looked up, so it is passed on but not kept
            logger.warning(f'FetchTV --> {event_name} for a recording without an id')
            return self.__result(recording.to_dict(), MessageTypeIn.RECORDINGS_UPDATE, MessageType.RECORDING)
        self._recordings.items[recording.id] = recording
        msg_command = MessageTypeIn.RECORDINGS_UPDATE
        if event_name == 'RECORD_PROGRAM_SUCCESS':
            self._recordings.future[recording.id] = recording
            msg_command = MessageTypeIn.RECORD_PROGRAM_SUCCESS
        elif event_name in ('RECORD_PROGRAM_STOP', 'RECORD_PROGRAM_CANCEL'):
            self._recordings.future.pop(recording.id, None)
            msg_command = MessageTypeIn[event_name]
        else:
            if event_name == 'RECORD_PROGRAM_START':
                msg_command = MessageTypeIn.RECORD_PROGRAM_START
            if recording.id in self._recordings.future:
                self._recordings.future[recording.id] = recording  # e.g. RECORDING_START_END_ADJUSTED
        return self.__result(recording.to_dict(), msg_command, MessageType.RECORDING)

    def update_media_state(self):
        return self.__msg_handler.send_media_state(self.terminal_id)

    def play_channel(self, channel_id: str):
        return self.__msg_handler.play_channel(self.terminal_id, channel_id)

    def record_channel(self, channel_id: str):
        return self.play_channel(channel_id) and self.__msg_handler.send_remote_key(self.terminal_id, RemoteKey.Record)

    def record_program(self, params: RecordProgramParameters):
        return self.__msg_handler.record_program(self.terminal_id, params)

    def cancel_recording(self, program_id: str):
        return self.__msg_handler.cancel_recording(self.terminal_id, program_id)

    def delete_recordings(self, recording_ids: List[int]):
        return self.__msg_handler.send_delete_recordings(self.terminal_id, recording_ids)

    def get_current_program(self) -> Optional[Program]:
        channel_id = self.state.channel_id
        if channel_id not in self.dvb_channels.keys():
            return None
        channel = self.dvb_channels[channel_id]
        return self.__msg_handler.fetchtv.get_program(channel, int(datetime.now().timestamp() * 1000))

    def record_series(self, params: RecordSeriesParameters):
        return self.__msg_handler.record_series(self.terminal_id, params)

    def cancel_series(self, program_id: str, series_link: str):
        return self.__msg_handler.cancel_series(self.terminal_id, program_id, series_link)


def _recording_id(value):
    """A recording id as the recordings dicts key it (an int), whatever form a list held it in"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def _in_order(ids) -> list:
    """Recording ids in a fixed order, so events come out the same way each time"""
    return sorted(ids, key=str)


class _Snapshot:
    """What a box's recordings and series were at one moment, to compare with a later state"""

    def __init__(self, recordings):
        self.items = dict(recordings.items)
        self.future = dict(recordings.future)
        self.active = {_recording_id(i) for i in recordings.active}
        self.series = {s.series_link: s for s in recordings.series}
