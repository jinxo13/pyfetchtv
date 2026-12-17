from typing import List, Optional
from urllib.parse import urlsplit, urlunsplit, parse_qs, urlencode

from pyfetchtv.api.const.channel_type import ChannelType
from pyfetchtv.api.json_objects.json_object import JsonObject, json_property


class Channel(JsonObject):

    @json_property(name='id')
    def id(self):
        return ''

    @json_property(name='epg_id')
    def epg_id(self):
        return 0

    @json_property(name='name')
    def name(self) -> str:
        return ''

    @json_property(name='isRecordable')
    def is_recordable(self):
        return False

    @json_property(name='image')
    def image_url(self):
        return ''

    @json_property(name='number')
    def number(self) -> Optional[int]:
        """The channel number (LCN) the box shows for this channel"""
        return None

    @json_property(path='$.source.dvb.triplet')
    def dvb_triplet(self) -> str:
        """DVB 'original_network_id:transport_stream_id:service_id'"""
        return ''

    def __triplet_part(self, pos: int) -> Optional[int]:
        parts = (self.dvb_triplet or '').split(':')
        try:
            return int(parts[pos]) if len(parts) == 3 else None
        except ValueError:
            return None

    @property
    def original_network_id(self) -> Optional[int]:
        return self.__triplet_part(0)

    @property
    def transport_stream_id(self) -> Optional[int]:
        """The multiplex: channels with the same original network and transport stream share one tuner"""
        return self.__triplet_part(1)

    @property
    def service_id(self) -> Optional[int]:
        """The DVB service id, which is the programme number in the stream's PAT"""
        return self.__triplet_part(2)

    @property
    def multiplex(self) -> Optional[str]:
        """'onid:tsid', identifying the multiplex, or None if unknown"""
        if self.transport_stream_id is None:
            return None
        return f'{self.original_network_id}:{self.transport_stream_id}'

    @json_property(name='primary')
    def is_primary(self) -> bool:
        return False

    @json_property(name='visible')
    def is_visible(self) -> bool:
        return True

    @json_property(name='regions')
    def regions(self) -> List[int]:
        return []

    def logo_url(self, width: int = 360, height: int = 203) -> str:
        """The channel logo resized by Fetch's image service (the image URL with its size changed)"""
        url = self.image_url or ''
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        if 'size' not in query:
            return url
        query['size'] = [f'{width}x{height}']
        return urlunsplit(parts._replace(query=urlencode(query, doseq=True)))

    @json_property(name='description')
    def description(self):
        return ''

    @json_property(name='is_4k')
    def is_4k(self):
        return False

    @json_property(name='isAudio')
    def __is_audio(self):
        return False

    @json_property(name='isVideo')
    def __is_video(self):
        return False

    @json_property(name='high_definition')
    def __high_definition(self):
        return False

    @property
    def high_definition(self):
        # The JSON field is always false, approximate based on channel name
        return self.__high_definition or "HD" in self.name

    @property
    def channel_type(self) -> ChannelType:
        if self.__is_audio and not self.__is_video:
            return ChannelType.Radio
        elif self.__is_video:
            return ChannelType.Television
        else:
            return ChannelType.Unknown
