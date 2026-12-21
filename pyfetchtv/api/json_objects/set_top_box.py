from enum import Enum
from typing import Dict

from pyfetchtv.api.json_objects.channel import Channel
from pyfetchtv.api.json_objects.json_object import JsonObject, json_property
from pyfetchtv.api.json_objects.recording import Recordings


class Hardware(JsonObject):

    @json_property(name='hardwareName')
    def name(self):
        return ''

    @json_property(name='hardwareType')
    def type(self) -> str:
        return ''

    @json_property(name='pvr')
    def is_pvr(self):
        return False

    @json_property(path='$.tuner.tunersAvailable')
    def tuners_available(self):
        return 0

    @json_property(path='$.tuner.maximumRecordingCount')
    def max_recordings(self):
        return 0


class Storage(JsonObject):

    @json_property(path='$.freeSize')
    def free_space(self):
        return 0

    @json_property(path='$.recordingsAllocation')
    def recordings_space(self):
        return 0


class PlayState(Enum):
    PAUSED = 'PAUSED'
    LIVE = 'LIVE'
    PLAYING = 'PLAYING'
    IDLE = 'IDLE'
    REWIND = 'REWIND'
    UNKNOWN = 'UNKNOWN'


class State(JsonObject):

    @json_property(name='playbackType')
    def playback_type(self):
        return ''

    @json_property(name='channelId')
    def channel_id(self):
        return ''

    @json_property(name='mediaTitle')
    def media_title(self):
        return ''

    @json_property(name='playBackState')
    def __play_state(self):
        return ''

    @property
    def play_state(self) -> PlayState:
        value = self.__play_state
        if value == 'UNPAUSED':
            return PlayState.PLAYING
        try:
            return PlayState(value)
        except ValueError:
            # New firmware states must not break serialisation of the whole box.
            return PlayState.UNKNOWN


class SetTopBox(JsonObject):

    def __init__(self, json):
        super().__init__(json)
        self._dvb_channels = {}
        self.__load(json)
        self._recordings = Recordings(self, json)

    def __load(self, json):
        hardware_json = dict(self._get_json_path_value(json, '$.sysInfo.hardwareCapabilities') or {})
        hardware_json['hardwareName'] = self._get_json_path_value(json, '$.sysInfo.hardwareName')
        hardware_json['hardwareType'] = self._get_json_path_value(json, '$.sysInfo.hardwareType')
        self._hardware = Hardware(hardware_json)
        self._storage = Storage(self._get_json_value(json, 'storageInfo', {}))
        self._state = State(self._get_json_value(json, 'state', {}))
        channels = [Channel(channel) for channel in self._get_json_value(json, 'dvbChannels', [])]
        self._dvb_channels.clear()
        self._dvb_channels.update({v.id: v for v in channels})

    def update(self, json):
        """Take a new snapshot of the box's whole state (I_AM_ALIVE) in place: this object, its recordings and their
        lists stay the same objects, so references to them stay current"""
        JsonObject.__init__(self, json)
        self.__load(json)
        self._recordings.update(json)

    @property
    def hardware(self) -> Hardware:
        return self._hardware

    @property
    def storage(self) -> Storage:
        return self._storage

    @property
    def dvb_channels(self) -> Dict[str, Channel]:
        return self._dvb_channels

    @property
    def recordings(self) -> Recordings:
        return self._recordings

    @property
    def state(self):
        return self._state

    @json_property(path='$.sysInfo.label')
    def label(self) -> str:
        return ''

    @json_property(name='ipAddress')
    def ip_address(self) -> str:
        return ''

    @json_property(name='standby')
    def is_in_standby(self) -> bool:
        return False

    @json_property(name='idle')
    def is_idle(self) -> bool:
        return False

    @json_property(path='$.sysInfo.terminalId')
    def terminal_id(self) -> str:
        return ''

    @json_property(path='$.sysInfo.macAddress')
    def mac_address(self) -> str:
        return ''

    @json_property(path='$.sysInfo.dlnaPort')
    def dlna_port(self) -> str:
        return ''

    @json_property(path='$.sysInfo.dlnaURL')
    def dlna_url(self) -> str:
        return ''

    @json_property(path='$.sysInfo.uptime')
    def up_from(self) -> int:
        return 0

    @json_property(path='$.sysInfo.suiVersion')
    def sui_version(self) -> str | None:
        """User interface version reported by this box."""
        return None

    @json_property(path='$.sysInfo.apiVersion')
    def api_version(self) -> str | int | None:
        """API version reported by this box."""
        return None
