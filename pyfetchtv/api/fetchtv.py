import secrets
import threading
from datetime import datetime, timedelta

import requests
import logging

from typing import Optional, Dict, List, Callable

from pyfetchtv.api.const.urls import URL_AUTHENTICATE, URL_MESSAGES, URL_EPG, URL_EPG_CHANNELS
from pyfetchtv.api.fetchtv_box import FetchTvBox
from pyfetchtv.api.fetchtv_interface import FetchTvInterface, SubscriberMessage
from pyfetchtv.api.fetchtv_messages import FetchTvMessageHandler
from pyfetchtv.api.json_objects.account import Account
from pyfetchtv.api.json_objects.channel import Channel
from pyfetchtv.api.json_objects.epg import Program
from pyfetchtv.api.json_objects.epg_channel import EpgChannel
from pyfetchtv.api.json_objects.epg_region import EpgRegion
from pyfetchtv.api.helpers.similarity import trigram_similarity

DEFAULT_DEVICE_ID = "xxxx"  # what every client sent before device_id could be given
STANDARD_HEADERS = {
    "Accept": "application/json",
    "X-FTV-Capabilities": "no_pin,android,v3.21.1.4988,tenplay_v2",
    "X-FTV-Timeout": "3",
    "X-FTV-DeviceID": DEFAULT_DEVICE_ID,
}


def new_device_id() -> str:
    """A random device id (16 hex digits, like an Android device's). Keep it and pass it every time: each new id
    may count as another device on the account."""
    return secrets.token_hex(8)

logger = logging.getLogger(__name__)

EPG_REFRESH_SEC = 60 * 60
FIND_MIN_MATCH = 0.2


class FetchTV(FetchTvInterface):

    def publish_to_subscribers(self, msg: SubscriberMessage):
        thread = threading.Thread(target=self.__publish_runnable, args=(msg,), daemon=True)
        thread.start()

    def __publish_runnable(self, msg: SubscriberMessage):
        callbacks = tuple(self.__subscribers.values())  # snapshot: subscribers may change while publishing
        for callback in callbacks:
            try:
                callback(msg)
            except Exception:
                logger.error('Callback to subscriber failed', exc_info=True)

    def add_subscriber(self, subscriber_id: str, callback: Callable[[SubscriberMessage], None]):
        self.__subscribers[subscriber_id] = callback

    def remove_subscriber(self, subscriber_id: str):
        if subscriber_id in self.__subscribers.keys():
            del self.__subscribers[subscriber_id]

    @property
    def epg(self) -> dict:
        with self.__epg_lock:
            return self.__epg

    @property
    def messages(self):
        return self.__message_handler.messages

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def __update_epg_periodic(self):
        while self.__connected:
            self.__update_epg()
            if self.__stop.wait(EPG_REFRESH_SEC):  # wait for an hour, or until closed
                break

    def __update_epg_async(self):
        # Never block the websocket thread with HTTP requests
        threading.Thread(target=self.__update_epg, daemon=True).start()

    def __update_epg(self):
        try:
            self.__load_epg()
        except Exception:
            logger.error('FetchTV --> EPG update failed', exc_info=True)

    def __load_epg(self):
        if not self.__epg_channels:
            response = self.__request('get epg channels', URL_EPG_CHANNELS, {})
            if not response:
                return
            self.__epg_channels = {k: EpgChannel(v) for k, v in response.get('channels', {}).items()}
            self.__epg_regions = {k: EpgRegion(v, k) for k, v in response.get('region_details', {}).items()}

        with self.__epg_lock:
            boxes = list(self.get_boxes().values())
            if not boxes:
                return
            channel_ids = set()
            for box in boxes:
                # Get EPG Ids for local channels
                channel_ids.update(str(v.epg_id) for v in box.dvb_channels.values())
            for_date = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            params = {
                "channel_ids": ','.join(channel_ids),
                "block": f"4-{int(for_date.timestamp() / 14400)}",
                "count": 42,
                "extended": 1,
                "off_air_catchup": 0,
                "include_catchup": 0
            }
            response = self.__request('update epg', URL_EPG, params)
            if response:
                self.__epg = response

    def get_epg(self, for_date=None) -> Dict[str, List[Program]]:
        result = {}
        for_date = datetime.now() if not for_date else for_date
        to_date = for_date + timedelta(days=2)
        for_date = int(for_date.timestamp() * 1000)
        to_date = int(to_date.timestamp() * 1000)
        with self.__epg_lock:
            if 'channels' not in self.__epg:
                return result
            channels = self.__epg['channels']
            synopses = self.__epg['synopses']
            program_fields = self.__epg['__meta__']['program_fields']
            pos_start = program_fields.index('start')
            pos_end = program_fields.index('end')
            for k, v in channels.items():
                result[k] = []
                for program in v:
                    if program[pos_end] < for_date or program[pos_start] > to_date:
                        continue
                    result[k].append(Program(program, synopses, program_fields))
            return result

    @property
    def epg_channels(self) -> Dict[str, EpgChannel]:
        return self.__epg_channels

    @property
    def epg_regions(self) -> Dict[str, EpgRegion]:
        return self.__epg_regions

    def get_program(self, channel: Channel, for_time_msec: int) -> Optional[Program]:
        with self.__epg_lock:
            epg_data = self.__epg
            channels = epg_data.get('channels', {})
            if str(channel.epg_id) not in channels:
                logger.error(f"Unable to find expected epg_channel [{channel.epg_id}] in {len(channels)} epg channels.")
                return None
            epg = channels[str(channel.epg_id)]
            program_fields = epg_data['__meta__']['program_fields']
            pos_start = program_fields.index('start')
            pos_end = program_fields.index('end')
            programs = [program for program in epg if program[pos_start] <= for_time_msec <= program[pos_end]]
            if len(programs) > 0:
                return Program(programs[0], epg_data['synopses'], program_fields)
            return None

    def find_program(self, name: str):
        with self.__epg_lock:
            epg_data = self.__epg
        if 'channels' not in epg_data:
            return []
        program_fields = epg_data['__meta__']['program_fields']
        synopses = epg_data['synopses']
        results = {}
        for epg_channel, rows in epg_data['channels'].items():
            for row in rows:
                program = Program(row, synopses, program_fields)
                match = self.__match_score(program, name)
                if match > FIND_MIN_MATCH:
                    self.__add_match(results, epg_channel, program, match)
        return sorted(results.values(), reverse=True, key=lambda x: x['match'])

    @staticmethod
    def __match_score(program: Program, name: str) -> float:
        return max(trigram_similarity(program.title or '', name),
                   trigram_similarity(program.episode_title or '', name))

    @staticmethod
    def __add_match(results: dict, epg_channel: str, program: Program, match: float):
        """Group matches of the same programme (title and episode) across channels"""
        found = results.setdefault(hash(program), {'match': match, 'program': program,
                                                   'program_ids': [], 'epg_channels': []})
        found['epg_channels'].append(epg_channel)
        found['program_ids'].append(program.program_id)

    @property
    def is_connected(self) -> bool:
        """Whether the login session is active, including during WebSocket retries."""
        return self.__connected

    @property
    def is_socket_connected(self) -> bool:
        """Whether this session's message socket is currently open."""
        return self.__connected and self.__message_handler.is_connected

    @property
    def account(self) -> Account:
        return self.__account

    def __init__(self, ping_sec=60, device_id: str = DEFAULT_DEVICE_ID):
        """
        :param ping_sec: how often to ping the boxes
        :param device_id: sent to Fetch at login (X-FTV-DeviceID). Give each app on the account its own, kept from
            run to run (see new_device_id): two clients logged in as the same device may disconnect each other.
        """
        super().__init__()
        if not isinstance(device_id, str) or not device_id.strip():
            raise ValueError("device_id must be a non-empty string")
        self.__headers = {**STANDARD_HEADERS, "X-FTV-DeviceID": device_id.strip()}
        self.__epg_channels = {}
        self.__epg_regions = {}
        self.__subscribers = {}
        self.__connected = False
        self.__session = requests.Session()
        self.__epg = {}
        self.__account = None  # type: Optional[Account]
        self.__set_top_boxes = {}  # type: Dict[str, SetTopBox]
        self.__message_handler = FetchTvMessageHandler('FetchTv', self, ping_sec)
        self.__epg_lock = threading.RLock()
        self.__stop = threading.Event()
        self.__epg_thread = None
        self.login_error: str | None = None

    def get_boxes(self) -> Dict[str, FetchTvBox]:
        """A snapshot of the boxes found so far, keyed by terminal id"""
        return dict(self.__set_top_boxes)

    def get_box(self, terminal_id: str):
        return self.__set_top_boxes[terminal_id] if terminal_id in self.__set_top_boxes.keys() else None

    def close(self):
        self.__connected = False
        self.__stop.set()
        if self.__epg_thread is not None:
            self.__epg_thread.join(timeout=10)
        self.__message_handler.close()
        self.__session.close()

    @property
    def device_id(self) -> str:
        """The device id sent to Fetch"""
        return self.__headers["X-FTV-DeviceID"]

    def login(self, activation_code: str, pin: str) -> bool:
        self.login_error = None
        if self.__connected:
            logger.warning("FetchTV --> already logged in, call close() before logging in again.")
            return True
        params = {}
        data = {"activation_code": activation_code, "pin": pin}
        response = self.__request('login', URL_AUTHENTICATE, params, data)
        if not response:
            return False
        cookie = self.__session.cookies.get("auth")
        if not cookie or not isinstance(response.get("terminals"), list):
            self.login_error = "INVALID_RESPONSE"
            return False
        logger.info("FetchTV --> login successful.")
        self.__account = Account(response)
        self.__connected = True
        self.__stop.clear()
        self.__epg_thread = threading.Thread(target=self.__update_epg_periodic, daemon=True)
        self.__epg_thread.start()
        self.__message_handler.connect(
            url=URL_MESSAGES,
            cookie="auth=" + cookie
        )
        for box in self.__account.terminals.values():
            logger.info(f"FetchTV --> Found box [{box.friendly_name}], Status: [{box.status}:{box.activation_status}]")
        return True

    def set_box(self, terminal_id, box_json: dict):
        """Add a box from its state (I_AM_ALIVE). A box already known stays the same object: processing that
        message updates it in place and reports what changed."""
        if terminal_id not in self.__set_top_boxes:
            self.__set_top_boxes[terminal_id] = FetchTvBox(self.__message_handler, box_json)
        self.__update_epg_async()

    def __request(self, action: str, url: str, params: dict, data: dict = None):
        try:
            response = self.__session.request(
                "POST" if data is not None else "GET", url,
                params=params, headers=self.__headers, data=data, timeout=(5, 30),
            )
            if response.status_code != 200:
                error = f"HTTP_{response.status_code}"
            else:
                payload = response.json()
                error = payload["__meta__"]["error"]
                if not error:
                    return payload
        except requests.Timeout:
            error = "TIMEOUT"
        except (ValueError, KeyError, TypeError):
            error = "INVALID_RESPONSE"
        except requests.RequestException:
            error = "NETWORK_ERROR"

        if action == "login":
            self.login_error = str(error)
        logger.error("FetchTV %s failed (%s)", action, error)
        return None
