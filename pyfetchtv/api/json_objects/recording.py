from typing import Dict, List

from pyfetchtv.api.json_objects.json_object import JsonObject, json_property
from pyfetchtv.api.json_objects.series import Series


class Recording(JsonObject):

    def __init__(self, box, json: dict):
        super().__init__(json)
        self.__terminal_id = box.terminal_id
        self.__dlna_url = box.dlna_url

    @property
    def terminal_id(self) -> str:
        return self.__terminal_id

    @property
    def dlna_url(self) -> str:
        return self.__dlna_url + str(self.disk_id)

    @json_property(name='diskId')
    def disk_id(self) -> int:
        return 0

    @json_property(name='id')
    def id(self) -> int:
        return 0

    @json_property(name='name')
    def name(self):
        return ''

    @json_property(name='channelId')
    def channel_id(self) -> str:
        return ''

    @json_property(name='programId')
    def program_id(self) -> int:
        return 0

    @json_property(name='description')
    def description(self) -> str:
        return ''

    @json_property(name='episodeTitle')
    def episode_title(self) -> str:
        return ''

    @json_property(name='seriesNumber')
    def season(self) -> str:
        return ''

    @json_property(name='episodeNumber')
    def episode(self) -> str:
        return ''

    @json_property(name='programStartDate')
    def program_start(self) -> int:
        return 0

    @json_property(name='programEndDate')
    def program_end(self) -> int:
        return 0

    @json_property(name='startDate')
    def record_start(self) -> int:
        return 0

    @json_property(name='endDate')
    def record_end(self) -> int:
        return 0

    @json_property(name='creationDate')
    def created(self) -> int:
        return 0

    @json_property(name='seriesLinkId')
    def series_id(self) -> str:
        return ''

    @json_property(name='epgProgramId')
    def epg_program_id(self) -> int:
        return 0

    @json_property(name='seriesCRID')
    def series_crid(self) -> str:
        return ''

    @json_property(name='programCRID')
    def program_crid(self) -> str:
        return ''

    @json_property(name='flags')
    def flags(self) -> int:
        return 0

    @json_property(name='channelName')
    def channel_name(self) -> str:
        return ''

    @json_property(name='channelNumber')
    def channel_number(self) -> int:
        return 0

    @json_property(name='parentalLevel')
    def parental_level(self) -> int:
        return 0

    @json_property(name='episodeId')
    def episode_id(self) -> int:
        return 0

    @json_property(name='currentPosition')
    def current_position(self) -> int:
        return 0

    @json_property(name='viewCount')
    def view_count(self) -> int:
        return 0

    @json_property(name='lastViewed')
    def last_viewed(self) -> int:
        return 0

    @json_property(name='size')
    def size(self) -> int:
        return 0

    @json_property(name='pendingDelete')
    def pending_delete(self) -> bool:
        return False

    def delete(self):
        self.set_value('pendingDelete', True)


class Recordings(JsonObject):

    def __init__(self, box, json: dict):
        super().__init__(json)
        self.__box = box
        self.__series = [Series(item) for item in self._get_json_value(json, 'seriesTagList', [])]
        self.__future = {}
        self.__active = list(self._get_json_value(json, 'activeRecordings', None) or [])
        self.set_future(json, 'currentFutureRecordings')
        self.__items = self.__by_id(self._get_json_value(json, 'recordings', []))

    def update(self, json: dict):
        """Take everything from a new snapshot of the box's state (I_AM_ALIVE), in place, so references to the
        lists and dicts stay current"""
        self.set_series([Series(item) for item in self._get_json_value(json, 'seriesTagList', None) or []])
        self.set_active(self._get_json_value(json, 'activeRecordings', None) or [])
        self.set_future(json, 'currentFutureRecordings')
        items = self.__by_id(self._get_json_value(json, 'recordings', []))
        self.__items.clear()
        self.__items.update(items)

    def set_future(self, json, tag):
        """Replace the scheduled recordings in place, so references to recordings.future stay current"""
        future = self.__by_id(self._get_json_value(json, tag, []))
        self.__future.clear()
        self.__future.update(future)

    def __by_id(self, items) -> Dict[int, 'Recording']:
        """Recordings keyed by id. One without an id (the box has sent one) is left out: it cannot be looked up."""
        return {item['id']: Recording(self.__box, item) for item in items or []
                if isinstance(item, dict) and item.get('id') is not None}

    def set_series(self, series: List[Series]):
        """Replace the series list in place, so references to recordings.series stay current"""
        self.__series[:] = series

    def set_active(self, recordings_ids: List[int]):
        """Replace the running recordings' ids in place, so references to recordings.active stay current"""
        self.__active[:] = list(recordings_ids or [])

    @property
    def series(self) -> List[Series]:
        return self.__series

    @property
    def future(self) -> Dict[int, Recording]:
        return self.__future

    @property
    def active(self) -> List[int]:
        return self.__active

    @property
    def items(self) -> Dict[int, Recording]:
        return self.__items

    @property
    def pending_delete(self) -> List[Recording]:
        return [item for item in self.__items.values() if item.pending_delete]
