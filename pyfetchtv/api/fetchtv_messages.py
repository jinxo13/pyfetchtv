import itertools
import json
import logging
import threading
import time
from datetime import datetime
from typing import List

from pyfetchtv.api.const.message_types import MessageTypeOut
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_box_interface import RecordSeriesParameters, RecordProgramParameters
from pyfetchtv.api.fetchtv_interface import FetchTvInterface, SubscriberMessage
from pyfetchtv.api.fetchtv_messages_interface import FetchTvMessagesInterface
from pyfetchtv.api.helpers.ws_message_handler import WsMessageHandler

logger = logging.getLogger(__name__)
KEPT_MESSAGES = 100  # the newest messages kept for messages (a burst of updates can hold dozens)


class FetchTvMessageHandler(WsMessageHandler, FetchTvMessagesInterface):

    @property
    def fetchtv(self) -> FetchTvInterface:
        return self.__fetchtv

    def __init__(self, name: str, fetchtv: FetchTvInterface, ping_sec: int = 60):
        super().__init__(name, ping_sec)
        self.__fetchtv = fetchtv
        self.__last_receive_time = None
        # A box that has said nothing for longer than this (two pings missed) has been away, for example while it
        # restarted: when it answers again, it is asked for its whole state, as what is held may be stale
        self.silent_after_sec = 2 * ping_sec + 15
        self._clock = time.monotonic
        self.__heard = {}  # terminal id -> when it last sent anything (self._clock)
        self.__away = set()  # terminal ids silent for that long since their last PONG
        self.__opened = False  # the socket has been open before: a later open is a reconnect
        self.__messages = []  # type: List[SubscriberMessage]
        self.__lock = threading.Lock()
        self.__sequence = itertools.count(1)
        self.__published = itertools.count(1)  # numbers the messages published, so a reader can tell what it missed

    @property
    def messages(self) -> List[SubscriberMessage]:
        with self.__lock:
            return list(self.__messages)

    @property
    def last_received(self) -> datetime:
        return self.__last_receive_time

    def keep_alive(self):
        account = self.__fetchtv.account
        if not account:
            return
        for key in self.__fetchtv.account.terminals.keys():
            self.send_ping(key)

    def _call_send_message(self, to: str, msg_type: MessageTypeOut, is_queueable=False, requires_settopbox=False,
                           only_paired_settopbox=False, values=None):
        msg = self.__create_msg(to, msg_type, is_queueable, requires_settopbox, only_paired_settopbox, values)
        logger.info(f'{self.name} --> Sending {msg_type.name} message to {to}')
        return self.send_message(msg)

    def send_ping(self, terminal_id: str):
        return self._call_send_message(terminal_id, MessageTypeOut.PING, only_paired_settopbox=True)

    def __create_msg(self, to: str, msg_type: MessageTypeOut, is_queueable=False, requires_settopbox=False,
                     only_paired_settopbox=False, values=None):
        result = {
            "to": to,
            "message": {
                "data": {
                },
                "type": msg_type.name,
                "isQueueable": is_queueable,
                "requiresSetTopBox": requires_settopbox,
                "onlyPairedSetTopBox": only_paired_settopbox
            }
        }
        if values:
            result['message'].update(values)
        result['message']['data']['messageId'] = f"{to}_{int(datetime.now().timestamp() * 1000)}_{next(self.__sequence)}"
        return result

    def send_is_alive(self, terminal_id):
        return self._call_send_message(terminal_id, MessageTypeOut.ARE_YOU_ALIVE, is_queueable=True,
                                       only_paired_settopbox=True)

    def send_remote_key(self, terminal_id: str, key: RemoteKey):
        sent = self._call_send_message(terminal_id, MessageTypeOut.KEYEVENT, requires_settopbox=True,
                                       values={"keyName": str(key.value)})
        if key == RemoteKey.Stop:
            self.send_media_state(terminal_id)
        return sent

    def send_keycode(self, terminal_id: str, key: str):
        if not key:
            raise ValueError('key must be a character')
        return self._call_send_message(terminal_id, MessageTypeOut.KEYCODE, requires_settopbox=True,
                                       values={"keyCode": ord(key[0])})

    def play_channel(self, terminal_id: str, channel_id: str):
        return self._call_send_message(terminal_id, MessageTypeOut.PLAY_CHANNEL, requires_settopbox=True,
                                       values={"channelId": int(channel_id)})

    def send_media_state(self, terminal_id: str):
        return self._call_send_message(terminal_id, MessageTypeOut.MEDIA_STATE, requires_settopbox=True)

    def send_future_recordings(self, terminal_id: str):
        return self._call_send_message(terminal_id, MessageTypeOut.FUTURE_RECORDINGS_LIST, requires_settopbox=True)

    def send_series_tag_list(self, terminal_id: str):
        return self._call_send_message(terminal_id, MessageTypeOut.SERIES_TAG_LIST, requires_settopbox=True)

    def send_delete_recordings(self, terminal_id: str, recording_ids: List[int]):
        recording_ids = list(recording_ids)
        return self._call_send_message(terminal_id,
                                       MessageTypeOut.PENDING_DELETE_RECORDINGS_BY_ID,
                                       requires_settopbox=True,
                                       values={
                                           'recordingIds': recording_ids,
                                           'startEventRequired': False,
                                           'progressEventRequired': False,
                                           'endEventRequired': False,
                                           'data': {
                                               'recordingIds': recording_ids
                                           }
                                       })

    def __note_heard(self, terminal_id: str) -> None:
        """Notes that the box was heard from, and that it had been away if it was silent for longer than
        silent_after_sec. It counts as away until its next PONG: a box restarting sends NOW_PLAYING minutes before
        it answers anything."""
        now = self._clock()
        last = self.__heard.get(terminal_id)
        self.__heard[terminal_id] = now
        if last is not None and now - last > self.silent_after_sec:
            self.__away.add(terminal_id)

    def on_open(self):
        logger.info(f'{self.name} --> Connected to FetchTV Web Socket')
        if self.__opened:
            self.__refresh_after_reconnect()
        self.__opened = True

    def __refresh_after_reconnect(self):
        """Asks each box for its whole state and its future recordings after a reconnect: what the box sent while
        the socket was down is lost, and an update sent soon after the reconnect has been seen not to arrive either,
        so what is held may be stale (a cancelled recording still listed as booked, for example)."""
        account = self.__fetchtv.account
        if not account:
            return
        for terminal_id in [*account.terminals]:  # a copy: set_box may add a box meanwhile
            logger.info(f'{self.name} --> Reconnected: asking {terminal_id} for its state')
            self.send_is_alive(terminal_id)
            self.send_future_recordings(terminal_id)

    def on_error(self, error: str):
        logger.info(f"{self.name} --> {error}")

    def __handle_untyped(self, content):
        # Other clients connecting to the account can produce these empty frames.
        if content == {'frag': 'MESSAGE', 'description': '', 'data': []}:
            return
        if content.get('frag') != 'SUBSCRIPTIONS_INITIALISED':
            logger.warning(f"{self.name} --> Received unknown message:\n{content}")

    def on_message(self, message):
        self.__last_receive_time = datetime.now()
        try:
            message = json.loads(message)
            content = message['message']
        except (ValueError, KeyError, TypeError):
            logger.warning(f"{self.name} --> Ignoring malformed message: {str(message)[:200]}")
            return
        if 'type' not in content:
            self.__handle_untyped(content)
            return
        msg_type = content['type']
        terminal_id = message.get('sender')
        if not terminal_id:
            logger.warning(f"{self.name} --> Ignoring {msg_type} message without a sender")
            return
        logger.info(f"{self.name} --> Received {msg_type} from {terminal_id}.")
        self.__note_heard(terminal_id)
        if msg_type == 'I_AM_ALIVE':
            self.__fetchtv.set_box(terminal_id, message['message']['data'])
        box = self.__fetchtv.get_box(terminal_id)
        if msg_type == 'PONG' and (not box or terminal_id in self.__away):
            if box:
                logger.info(f"{self.name} --> {terminal_id} answers again after a silence: asking for its state")
            self.__away.discard(terminal_id)
            self.send_is_alive(terminal_id)
        if not box:
            return
        for msg in box.process_message_events(message):
            with self.__lock:
                msg.sequence = next(self.__published)
                if len(self.__messages) >= KEPT_MESSAGES:
                    self.__messages.pop(0)
                self.__messages.append(msg)
            self.__fetchtv.publish_to_subscribers(msg)

    def record_program(self, terminal_id: str, params: RecordProgramParameters):
        return self._call_send_message(terminal_id, MessageTypeOut.RECORD_PROGRAM, requires_settopbox=True, values={
            "channelId": params.channel_id,
            "programId": params.program_id,
            "epgProgramId": params.epg_program_id,
            "lagTime": params.lag_time_min,
            "leadTime": params.lead_time_min,
            "protected": params.protect_item
        })

    def cancel_recording(self, terminal_id: str, program_id: str):
        return self._call_send_message(terminal_id, MessageTypeOut.RECORD_PROGRAM_CANCEL, requires_settopbox=True, values={
            "programId": program_id
        })

    def cancel_series(self, terminal_id: str, program_id: str, series_link: str):
        return self._call_send_message(terminal_id, MessageTypeOut.DISABLE_SERIES_TAG, requires_settopbox=True, values={
            "programId": program_id,
            "seriesLinkId": series_link
        })

    def record_series(self, terminal_id: str, params: RecordSeriesParameters):
        return self._call_send_message(terminal_id, MessageTypeOut.ENABLE_SERIES_TAG, requires_settopbox=True, values={
            "seriesLink": params.series_link,
            "channelId": params.channel_id,
            "epgProgramId": params.epg_program_id,
            "programId": params.program_id,
            "leadTime": params.lead_time_min,
            "lagTime": params.lag_time_min,
            "episodesToKeep": params.num_episodes_to_keep,
            "seasonsVal": params.start_season
        })
