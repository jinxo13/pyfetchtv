from typing import Dict, List, Optional, Sequence

from pyfetchtv.api.json_objects.json_object import JsonObject

# The guide's field order before program_fields was read by name. Used when no field list is given.
DEFAULT_PROGRAM_FIELDS = ('id', 'title', 'start', 'end', 'synopsis_id', 'rating', 'warnings', 'flags', 'genre',
                          'series_link', 'episode_title', 'series_no', 'episode_no', 'series_id', 'program_id')


class Program(JsonObject):
    """
    One guide programme: a row of the EPG response, read by the names in ``__meta__.program_fields``.

    Note the naming: the guide's ``id`` field is :attr:`program_id`, and the guide's ``program_id`` field is
    :attr:`epg_program_id` (the value ``RecordProgramParameters.epg_program_id`` expects).
    """

    def __init__(self, json: Sequence, synopses: Dict[str, str], fields: Optional[Sequence[str]] = None):
        super().__init__({})
        self.__values = json
        self.__index = {name: pos for pos, name in enumerate(fields or DEFAULT_PROGRAM_FIELDS)}
        self.__synopsis = (synopses or {}).get(str(self.synopsis_id), '')

    def get(self, field: str, default=None):
        """The value of a guide field by its name in program_fields, or default if the guide does not have it"""
        pos = self.__index.get(field)
        if pos is None or pos >= len(self.__values):
            return default
        return self.__values[pos]

    @property
    def fields(self) -> List[str]:
        """The guide field names available for this programme"""
        return [name for name, pos in self.__index.items() if pos < len(self.__values)]

    def __hash__(self):
        return hash((self.title, self.episode_title, self.series_no, self.episode_no))

    def __eq__(self, other):
        return isinstance(other, Program) and hash(other) == hash(self)

    @property
    def synopsis(self):
        return self.__synopsis

    @property
    def program_id(self) -> str:
        return self.get('id')

    @property
    def title(self) -> str:
        return self.get('title', '')

    @property
    def start(self) -> int:
        return self.get('start')

    @property
    def end(self) -> int:
        return self.get('end')

    @property
    def synopsis_id(self) -> int:
        return self.get('synopsis_id')

    @property
    def rating(self) -> int:
        return self.get('rating')

    @property
    def warnings(self) -> str:
        return self.get('warnings')

    @property
    def flags(self) -> int:
        return self.get('flags')

    @property
    def genre(self) -> str:
        return self.get('genre')

    @property
    def series_link(self) -> str:
        return self.get('series_link')

    @property
    def episode_title(self) -> str:
        return self.get('episode_title', '')

    @property
    def series_no(self) -> str:
        return self.get('series_no', '')

    @property
    def episode_no(self) -> str:
        return self.get('episode_no', '')

    @property
    def series_id(self) -> str:
        return self.get('series_id')

    @property
    def epg_program_id(self) -> str:
        return self.get('program_id')

    @property
    def series_crid(self) -> str:
        return self.get('series_crid')

    @property
    def program_crid(self) -> str:
        return self.get('program_crid')

    @property
    def episode_id(self) -> int:
        return self.get('episode_id')
