"""Synthetic FetchTV JSON, shaped like the real API responses but containing no real account data."""
import copy

TERMINAL_ID = "100|AA:BB:CC:DD:EE:FF"
DLNA_URL = "http://192.0.2.10:49152/web/"


def channel_json(channel_id="10", epg_id=500, name="ABC HD", **extra):
    result = {"id": channel_id, "epg_id": epg_id, "name": name, "isRecordable": True,
              "image": "img.png", "description": "d", "is_4k": False,
              "isAudio": False, "isVideo": True, "high_definition": False}
    result.update(extra)
    return result


def recording_json(rec_id=1, disk_id=7, name="Show", **extra):
    result = {"id": rec_id, "diskId": disk_id, "name": name, "channelId": "10", "programId": 99,
              "episodeTitle": "Ep", "seriesNumber": "1", "episodeNumber": "2", "size": 1234,
              "pendingDelete": False, "seriesLinkId": "S1"}
    result.update(extra)
    return result


def series_json(series_id="S1", name="Series"):
    return {"id": series_id, "name": name, "channelId": "10", "priority": 1, "leadTime": 0,
            "lagTime": 0, "latestSeason": "1", "latestEpisode": "2", "modifiedDate": 5}


def box_json():
    return copy.deepcopy({
        "sysInfo": {
            "terminalId": TERMINAL_ID, "label": "Lounge", "macAddress": "AA:BB:CC:DD:EE:FF",
            "dlnaPort": "49152", "dlnaURL": DLNA_URL, "uptime": 42,
            "hardwareName": "Gen4", "hardwareType": "PVR",
            "hardwareCapabilities": {"pvr": True, "tuner": {"tunersAvailable": 3, "maximumRecordingCount": 4}},
        },
        "storageInfo": {"freeSize": 100, "recordingsAllocation": 200},
        "state": {"playbackType": "LIVE", "channelId": "10", "mediaTitle": "News", "playBackState": "LIVE"},
        "ipAddress": "192.0.2.10", "standby": False, "idle": True,
        "dvbChannels": [channel_json("10", 500), channel_json("11", 501, "SBS")],
        "activeRecordings": [],
        "recordings": [recording_json(1, 7), recording_json(2, 8, "Other")],
        "currentFutureRecordings": [recording_json(3, 9, "Future")],
        "seriesTagList": [series_json()],
    })


def envelope(msg_type, data=None, sender=TERMINAL_ID, **extra):
    message = {"type": msg_type, "data": {} if data is None else data}
    message.update(extra)
    return {"sender": sender, "message": message}


# program_fields as the live guide sends them (Dec 2026). Field 14 is "program_id".
LIVE_PROGRAM_FIELDS = ["id", "title", "start", "end", "synopsis_id", "rating", "warnings", "flags", "genre",
                       "series_link", "episode_title", "series_no", "episode_no", "series_id", "program_id",
                       "series_crid", "program_crid", "episode_id", "team1", "team2", "match_id", "competition_id",
                       "sport_id", "hashed_program_id"]
LEGACY_PROGRAM_FIELDS = LIVE_PROGRAM_FIELDS[:15]


def program_row(program_id="p1", title="News", start=1000, end=2000, synopsis_id=1, episode_title="Ep",
                fields=None):
    """A guide row with its values in the order of fields (default: the legacy 15-field order)"""
    values = {"id": program_id, "title": title, "start": start, "end": end, "synopsis_id": synopsis_id,
              "rating": "PG", "warnings": "", "flags": 0, "genre": "News", "series_link": "SL",
              "episode_title": episode_title, "series_no": "1", "episode_no": "2", "series_id": "SID",
              "program_id": "EP1", "series_crid": "crid://s/1", "program_crid": "crid://p/1",
              "episode_id": 77, "hashed_program_id": "h1"}
    return [values.get(name) for name in (fields or LEGACY_PROGRAM_FIELDS)]


def epg_json(fields=None):
    fields = list(fields or LIVE_PROGRAM_FIELDS)
    return {
        "__meta__": {"error": None, "program_fields": fields},
        "synopses": {"1": "A synopsis"},
        "channels": {"500": [program_row("p1", "News", 1000, 2000, fields=fields),
                             program_row("p2", "Hunted", 2000, 3000, 2, "Chase", fields=fields)],
                     "501": [program_row("p3", "News", 1000, 2000, fields=fields)]},
    }


EPG_CHANNELS_JSON = {
    "__meta__": {"error": None},
    "channels": {"500": {"epg_id": 500, "regions": [1], "name": "ABC HD", "description": "d", "flags": 0,
                         "image": "a.png", "high_definition": False}},
    "region_details": {"1": ["QLD", "Brisbane"]},
}
