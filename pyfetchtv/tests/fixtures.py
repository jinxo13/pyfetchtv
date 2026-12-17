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
    message = {"type": msg_type, "data": data or {}}
    message.update(extra)
    return {"sender": sender, "message": message}


def program_row(program_id="p1", title="News", start=1000, end=2000, synopsis_id=1, episode_title="Ep"):
    return [program_id, title, start, end, synopsis_id, "PG", "", 0, "News", "SL", episode_title, "1", "2", "SID", "EP1"]


def epg_json():
    fields = ["id", "title", "start", "end", "synopsis_id", "rating", "warnings", "flags", "genre",
              "series_link", "episode_title", "series_no", "episode_no", "series_id", "epg_program_id"]
    return {
        "__meta__": {"error": None, "program_fields": ["id", "title", "start", "end"] + fields[4:]},
        "synopses": {"1": "A synopsis"},
        "channels": {"500": [program_row("p1", "News", 1000, 2000), program_row("p2", "Hunted", 2000, 3000, 2, "Chase")],
                     "501": [program_row("p3", "News", 1000, 2000)]},
    }


EPG_CHANNELS_JSON = {
    "__meta__": {"error": None},
    "channels": {"500": {"epg_id": 500, "regions": [1], "name": "ABC HD", "description": "d", "flags": 0,
                         "image": "a.png", "high_definition": False}},
    "region_details": {"1": ["QLD", "Brisbane"]},
}
