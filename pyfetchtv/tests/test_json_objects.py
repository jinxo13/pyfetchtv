import unittest

from pyfetchtv.api.const.channel_type import ChannelType
from pyfetchtv.api.helpers import json_utils
from pyfetchtv.api.json_objects.account import Account
from pyfetchtv.api.json_objects.channel import Channel
from pyfetchtv.api.json_objects.epg import Program
from pyfetchtv.api.json_objects.epg_channel import EpgChannel
from pyfetchtv.api.json_objects.epg_region import EpgRegion
from pyfetchtv.api.json_objects.json_object import JsonObject
from pyfetchtv.api.json_objects.recording import Recording, Recordings
from pyfetchtv.api.json_objects.series import Series
from pyfetchtv.api.json_objects.set_top_box import SetTopBox, State, PlayState
from pyfetchtv.tests import fixtures


class JsonUtilsTests(unittest.TestCase):
    def test_values_and_paths(self):
        data = {"a": 1, "b": {"c": 2}}
        self.assertEqual(json_utils.json_get_value(data, "a"), 1)
        self.assertEqual(json_utils.json_get_value(data, "x", "dflt"), "dflt")
        self.assertTrue(json_utils.json_has_value(data, "a"))
        self.assertFalse(json_utils.json_has_value(data, "x"))
        self.assertEqual(json_utils.json_get_path_value(data, "$.b.c"), 2)
        self.assertEqual(json_utils.json_get_path_value(data, "$.b.zzz", 9), 9)

    def test_path_is_parsed_once(self):
        json_utils._parse.cache_clear()
        for _ in range(3):
            json_utils.json_get_path_value({"a": 1}, "$.a")
        self.assertEqual(json_utils._parse.cache_info().misses, 1)


class VersionMetadataTests(unittest.TestCase):
    def test_release_and_box_versions(self):
        account = Account({"terminals": [], "release": {
            "software_version": "4.9 Jervis Bay", "firmware": {"version": "3.7.12261"}}})
        box = SetTopBox({"sysInfo": {"suiVersion": "4.8", "apiVersion": "2"}})
        self.assertEqual(account.software_version, "4.9 Jervis Bay")
        self.assertEqual(account.to_dict()["firmware_version"], "3.7.12261")
        self.assertEqual(box.sui_version, "4.8")
        self.assertEqual(box.to_dict()["api_version"], "2")
        self.assertNotIn("firmware_version", box.to_dict())

    def test_missing_versions(self):
        account = Account({"terminals": []})
        box = SetTopBox({})
        self.assertIsNone(account.software_version)
        self.assertIsNone(account.firmware_version)
        self.assertIsNone(box.sui_version)
        self.assertIsNone(box.api_version)


class SetTopBoxTests(unittest.TestCase):
    def setUp(self):
        self.box = SetTopBox(fixtures.box_json())

    def test_properties(self):
        self.assertEqual(self.box.terminal_id, fixtures.TERMINAL_ID)
        self.assertEqual(self.box.label, "Lounge")
        self.assertEqual(self.box.ip_address, "192.0.2.10")
        self.assertEqual(self.box.dlna_url, fixtures.DLNA_URL)
        self.assertEqual(self.box.hardware.name, "Gen4")
        self.assertEqual(self.box.hardware.tuners_available, 3)
        self.assertEqual(self.box.hardware.max_recordings, 4)
        self.assertEqual(self.box.storage.free_space, 100)
        self.assertEqual(self.box.storage.recordings_space, 200)
        self.assertEqual(set(self.box.dvb_channels), {"10", "11"})

    def test_a_box_with_almost_no_data_can_be_created(self):
        box = SetTopBox({})
        self.assertEqual(box.terminal_id, "")
        self.assertEqual(box.dvb_channels, {})
        self.assertEqual(box.recordings.items, {})
        self.assertEqual(box.recordings.active, [])
        self.assertIsNone(box.hardware.name)

    def test_full_dict_expands_nested_objects(self):
        result = self.box.to_dict(full=True)
        self.assertEqual(set(result["dvb_channels"]), {"10", "11"})
        self.assertEqual(result["dvb_channels"]["10"]["name"], "ABC HD")
        recordings = self.box.recordings.to_dict(full=True)
        self.assertEqual(recordings["series"][0]["id"], "S1")
        self.assertEqual(set(recordings["items"]), {1, 2})

    def test_plain_lists_and_dicts_are_left_alone(self):
        class Plain(JsonObject):
            @property
            def numbers(self):
                return [1, 2]

            @property
            def mapping(self):
                return {"a": 1}

        self.assertEqual(Plain({}).to_dict(), {"numbers": [1, 2], "mapping": {"a": 1}})

    def test_missing_fields_use_defaults(self):
        self.assertEqual(Series({}).name, "")
        self.assertEqual(Recording(self.box, {}).size, 0)

    def test_to_dict_only_has_plain_values(self):
        result = self.box.to_dict()
        self.assertEqual(result["label"], "Lounge")
        self.assertEqual(result["dvb_channels"], 2)  # collections of objects are summarised as a count
        self.assertEqual(result["recordings"]["items"], 2)
        full = self.box.recordings.to_dict(full=True)
        self.assertEqual(len(full["series"]), 1)
        self.assertEqual(self.box.recordings.to_dict()["series"], 1)  # summarised to a count

    def test_state(self):
        self.assertEqual(self.box.state.play_state, PlayState.LIVE)
        self.box.state.set_value("playBackState", "UNPAUSED")
        self.assertEqual(self.box.state.play_state, PlayState.PLAYING)
        self.assertEqual(State({"playBackState": "PAUSED"}).play_state, PlayState.PAUSED)
        self.assertEqual(self.box.state.to_dict()["play_state"], "PLAYING")


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.box = SetTopBox(fixtures.box_json())

    def test_recordings(self):
        recordings = self.box.recordings
        self.assertEqual(set(recordings.items), {1, 2})
        self.assertEqual(set(recordings.future), {3})
        self.assertEqual(recordings.series[0].series_link, "S1")
        self.assertEqual(recordings.active, [])
        recordings.set_active([1])
        self.assertEqual(recordings.active, [1])

    def test_dlna_url_and_delete(self):
        recording = self.box.recordings.items[1]
        self.assertEqual(recording.dlna_url, fixtures.DLNA_URL + "7")
        self.assertEqual(recording.terminal_id, fixtures.TERMINAL_ID)
        self.assertEqual(self.box.recordings.pending_delete, [])
        recording.delete()
        self.assertEqual(self.box.recordings.pending_delete, [recording])

    def test_recording_and_series_details(self):
        rec = Recording(self.box, fixtures.recording_json(epgProgramId=5, seriesCRID="s", programCRID="p", flags=3,
                                                          channelName="ABC", channelNumber=20, parentalLevel=40))
        self.assertEqual((rec.epg_program_id, rec.series_crid, rec.program_crid, rec.flags),
                         (5, "s", "p", 3))
        self.assertEqual((rec.channel_name, rec.channel_number, rec.parental_level), ("ABC", 20, 40))
        series = Series(dict(fixtures.series_json(), channelName="ABC", channelNumber=20, episodesToKeep=2,
                             seasonsVal=1, pinned=True))
        self.assertEqual((series.channel_name, series.channel_number, series.episodes_to_keep, series.seasons,
                          series.pinned), ("ABC", 20, 2, 1, True))

    def test_recordings_without_an_id_are_left_out(self):
        # the box has sent one; kept under None it broke apps that read every recording's id
        recordings = Recordings(self.box, {"recordings": [{"id": 1}, {"id": None}, {"name": "no id"}, "junk"],
                                           "currentFutureRecordings": [{"id": None}, {"id": 2}]})
        self.assertEqual(list(recordings.items), [1])
        self.assertEqual(list(recordings.future), [2])

    def test_recordings_without_optional_lists(self):
        recordings = Recordings(self.box, {"activeRecordings": [1]})
        self.assertEqual(recordings.items, {})
        self.assertEqual(recordings.series, [])


class ChannelAndAccountTests(unittest.TestCase):
    def test_channel_types(self):
        self.assertEqual(Channel(fixtures.channel_json()).channel_type, ChannelType.Television)
        audio = Channel(fixtures.channel_json(isAudio=True, isVideo=False))
        self.assertEqual(audio.channel_type, ChannelType.Radio)
        self.assertEqual(Channel({}).channel_type, ChannelType.Unknown)

    def test_high_definition_is_inferred_from_name(self):
        self.assertTrue(Channel(fixtures.channel_json(name="ABC HD")).high_definition)
        self.assertFalse(Channel(fixtures.channel_json(name="ABC")).high_definition)

    def test_channel_number_multiplex_and_logo(self):
        logo = ("http://static.fetchtv.com.au/v4/images/?image_url=http%3A%2F%2Fx%2Flogo.png&size=110x62")
        channel = Channel(fixtures.channel_json("10", 500, number=20, primary=True, visible=True, regions=[39],
                                                image=logo, source={"dvb": {"triplet": "4112:579:709"}}))
        self.assertEqual((channel.number, channel.is_primary, channel.is_visible, channel.regions),
                         (20, True, True, [39]))
        self.assertEqual((channel.original_network_id, channel.transport_stream_id, channel.service_id),
                         (4112, 579, 709))
        self.assertEqual(channel.multiplex, "4112:579")
        self.assertEqual(channel.logo_url(300, 169),
                         "http://static.fetchtv.com.au/v4/images/?image_url=http%3A%2F%2Fx%2Flogo.png&size=300x169")

    def test_channel_without_dvb_source(self):
        channel = Channel(fixtures.channel_json("10", 500, source={"dvb": {"triplet": "a:b:c"}}, image="x.png"))
        self.assertIsNone(channel.service_id)
        self.assertIsNone(channel.multiplex)
        self.assertEqual(channel.logo_url(), "x.png")
        bare = Channel(fixtures.channel_json("10", 500))
        self.assertEqual((bare.number, bare.dvb_triplet, bare.multiplex), (None, '', None))

    def test_account_terminals(self):
        account = Account({"terminals": [{"id": "t1", "friendly_name": "Lounge", "pvr": True}]})
        self.assertEqual(account.terminals["t1"].friendly_name, "Lounge")
        self.assertTrue(account.terminals["t1"].has_pvr)


class EpgObjectTests(unittest.TestCase):
    def test_program(self):
        program = Program(fixtures.program_row(), {"1": "A synopsis"})
        self.assertEqual(program.title, "News")
        self.assertEqual((program.start, program.end), (1000, 2000))
        self.assertEqual(program.synopsis, "A synopsis")
        self.assertEqual(program.program_id, "p1")
        self.assertEqual(program.epg_program_id, "EP1")
        self.assertEqual(program.series_id, "SID")
        self.assertEqual(program.series_link, "SL")
        self.assertEqual(program.episode_title, "Ep")
        self.assertEqual((program.series_no, program.episode_no), ("1", "2"))
        self.assertEqual((program.rating, program.warnings, program.flags, program.genre), ("PG", "", 0, "News"))

    def test_program_equality_ignores_time(self):
        a = Program(fixtures.program_row("p1", start=1), {})
        b = Program(fixtures.program_row("p2", start=9), {})
        self.assertEqual(a, b)
        self.assertEqual(len({a, b}), 1)
        self.assertNotEqual(a, Program(fixtures.program_row(title="Other"), {}))
        self.assertNotEqual(a, "News")
        self.assertEqual(a.synopsis, "")  # unknown synopsis id

    def test_program_reads_live_fields_by_name(self):
        fields = fixtures.LIVE_PROGRAM_FIELDS
        program = Program(fixtures.program_row(fields=fields), {"1": "A synopsis"}, fields)
        self.assertEqual((program.program_id, program.epg_program_id), ("p1", "EP1"))
        self.assertEqual(program.synopsis, "A synopsis")
        self.assertEqual((program.get("series_crid"), program.get("program_crid")), ("crid://s/1", "crid://p/1"))
        self.assertEqual(program.get("episode_id"), 77)
        self.assertEqual(program.fields, fields)

    def test_program_field_order_does_not_matter(self):
        fields = list(reversed(fixtures.LIVE_PROGRAM_FIELDS))
        program = Program(fixtures.program_row(fields=fields), {"1": "A synopsis"}, fields)
        self.assertEqual((program.program_id, program.title, program.start, program.end), ("p1", "News", 1000, 2000))
        self.assertEqual((program.epg_program_id, program.series_link, program.series_id), ("EP1", "SL", "SID"))
        self.assertEqual((program.episode_title, program.series_no, program.episode_no), ("Ep", "1", "2"))
        self.assertEqual((program.rating, program.warnings, program.flags, program.genre), ("PG", "", 0, "News"))
        self.assertEqual(program.synopsis, "A synopsis")
        self.assertEqual(program, Program(fixtures.program_row(), {}))

    def test_program_missing_fields_use_defaults(self):
        fields = ["id", "title", "start", "end", "not_in_row"]
        program = Program(["p1", "News", 1, 2], None, fields)
        self.assertIsNone(program.epg_program_id)
        self.assertEqual((program.episode_title, program.series_no, program.episode_no), ("", "", ""))
        self.assertIsNone(program.get("not_in_row"))
        self.assertEqual(program.get("series_crid", "none"), "none")
        self.assertEqual(program.synopsis, "")
        self.assertEqual(program.fields, ["id", "title", "start", "end"])
        hash(program)

    def test_program_hash_tolerates_null_values(self):
        row = fixtures.program_row()
        row[10:13] = [None, None, 3]  # episode_title, series_no, episode_no as the guide may send them
        self.assertEqual(Program(row, {}), Program(list(row), {}))

    def test_program_crids(self):
        fields = fixtures.LIVE_PROGRAM_FIELDS
        program = Program(fixtures.program_row(fields=fields), {}, fields)
        self.assertEqual((program.series_crid, program.program_crid, program.episode_id),
                         ("crid://s/1", "crid://p/1", 77))

    def test_program_to_dict(self):
        fields = fixtures.LIVE_PROGRAM_FIELDS
        result = Program(fixtures.program_row(fields=fields), {}, fields).to_dict()
        self.assertEqual((result["program_id"], result["epg_program_id"]), ("p1", "EP1"))

    def test_epg_channel_and_region(self):
        channel = EpgChannel(fixtures.EPG_CHANNELS_JSON["channels"]["500"])
        self.assertEqual((channel.id, channel.name, channel.regions, channel.type), (500, "ABC HD", [1], "tv"))
        self.assertTrue(channel.high_definition)
        self.assertTrue(channel.image_url.endswith("a.png"))
        self.assertEqual(EpgChannel({"flags": 4}).type, "radio")
        region = EpgRegion(["SA", "Adelaide"], "1")
        self.assertEqual((region.id, region.state, region.location), ("1", "SA", "Adelaide"))
