from pyfetchtv.api.json_objects.json_object import JsonObject, json_property
from pyfetchtv.api.json_objects.terminal import Terminal


class Account(JsonObject):
    def __init__(self, json):
        super().__init__(json)
        self.__terminals = {}
        for terminal in json['terminals']:
            terminal = Terminal(terminal)
            self.__terminals[terminal.id] = terminal

    @property
    def terminals(self):
        return self.__terminals

    @json_property(path='$.release.software_version')
    def software_version(self) -> str | None:
        """Software release advertised at login."""
        return None

    @json_property(path='$.release.firmware.version')
    def firmware_version(self) -> str | None:
        """Firmware release advertised at login, independent of the active box image."""
        return None
