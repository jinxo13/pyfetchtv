# Changelog

## 0.8.3 (2026-12-22)

### Added
- Expose software and firmware release versions on the account and UI and API versions on each box.

## 0.8.2 (2026-12-20)

### Added
- Use `is_socket_connected` to check whether the message socket is open.
- Document how to create and reuse a separate client ID for each application.

### Fixed
- Retry failed initial socket connections, stop retries on close and ignore messages from replaced sockets.
- Recognise rewind and handle unknown playback states without interrupting box updates.

## 0.8.1 (2026-12-20)

### Fixed
- When the message connection closes, it reconnects at once (after 0.5 s, waiting longer while attempts keep
  failing, up to a minute) instead of at the next send, which was often the next ping up to `ping_sec` later. An
  attempt that failed to connect used to leave no connection at all until a send failed.
- A connection that still sends but receives nothing is replaced: when nothing at all has been received for
  `2 * ping_sec + 15` seconds (two pings unanswered), it reconnects. Seen live: a connection received nothing for
  five and a half minutes, with no error, while its pings kept going out, and the app showed a stale state
  throughout. While reconnects bring nothing (a box that is off), the silence allowed doubles each time, up to
  15 minutes.
## 0.8.0 (2026-12-20)

### Added
- After a reconnect, what changed on a box while the connection was down is published to subscribers as the messages
  the box would have sent (`RECORD_PROGRAM_STOP`, `RECORD_PROGRAM_CANCEL`, `RECORD_PROGRAM_SUCCESS`,
  `RECORD_PROGRAM_START`, `RECORDINGS_DELETE`, `RECORDINGS_UPDATE`, `SERIES_ADDED`, `SERIES_CANCELLED`), before
  `BOX_FOUND`. The box sends none for that time, so an app waiting for a cancel it asked for just before the
  connection dropped never heard of it.
- Every command (`record_program`, `cancel_recording`, `delete_recordings`, `record_series`, `cancel_series`,
  `play_channel`, `send_key`, `record_channel`, and the message handler's `send_*`) returns whether it was sent.
  A command sent while the connection is down is not sent later; it used to fail silently.
- Published messages carry a `sequence` number (also in `to_dict()`), one more than the message before.

### Changed
- When a box sends its whole state (`I_AM_ALIVE`, after every reconnect), the box object is updated in place instead
  of being replaced: `get_box` returns the same object, and `recordings.items`, `future`, `active`, `series` and
  `dvb_channels` stay the same dicts and lists. An app that kept the box saw its state freeze after the first
  reconnect.
- `messages` keeps the newest 100 messages, not 11: one update from the box can hold more than that.

## 0.7.4 (2026-12-19)

### Fixed
- After the message connection reconnects, `FetchTvMessageHandler` asks each box for its whole state
  (`ARE_YOU_ALIVE`) and its future recordings. Messages the box sent while the connection was down were lost, and
  an update it sent 24 s after a reconnect was seen not to arrive either (later ones did), so an app could keep
  showing a cancelled recording as booked or recording.

## 0.7.3 (2026-12-19)

### Added
- `FetchTV(device_id=...)` sets the device id sent to Fetch at login (`X-FTV-DeviceID`), which was always `xxxx`
  for every client, and `new_device_id()` makes a random one. Two apps on the same account sent the same id and
  may have been disconnecting each other's message connection. An app should make its id once and keep it, as each
  new id may count as another device. The default is still `xxxx`.

## 0.7.2 (2026-12-19)

### Changed
- No longer depends on `fuzzy-match` or `numpy`: programme search scores names with a built-in trigram similarity
  (`pyfetchtv.api.helpers.similarity`) that gives the same scores. Installs are much smaller.
- The readme says plainly that this is an unofficial client, not affiliated with Fetch TV.
- Package metadata for PyPI: a description, keywords, classifiers, changelog and issue links, and the licence as
  an SPDX expression (the old form is deprecated in setuptools).

### Fixed
- Searching with a name that has no words in it no longer fails (the old score was `None` for two empty texts).

## 0.7.1 (2026-12-19)

### Fixed
- `FetchTvMessageHandler` now asks a box it already knows for its whole state (`ARE_YOU_ALIVE`) when the box
  answers a `PING` again after being silent for longer than `silent_after_sec` (two ping intervals plus 15 s),
  such as after a restart; before, the box's state (standby, recordings) stayed stale until it reported a change.
  The box counts as away until its next `PONG`, as a restarting box sends `NOW_PLAYING` before it answers pings.
- A recording the box sends without an id is no longer kept (under `None`, or `0` when the field is missing):
  apps that read every recording's id failed on it (a channel scan stopped at once). An update for one is still
  passed on, with a warning.

## 0.7.0 (2026-12-19)

### Changed
- Licensed under the MIT licence.

### Added
- `SERIES_TAG_LIST` messages are parsed: `recordings.series` is replaced by the box's list, and subscribers get
  a `SERIES_ADDED` or `SERIES_CANCELLED` event for each change, then `SERIES_TAG_LIST` (group `SERIES`) with
  the whole list. The box confirms series changes this way rather than with `RECORDINGS_UPDATE`.
- `FetchTvBox.process_message_events()` returns every event a message produces; `process_message()` still
  returns one (the last).
- `Program.get(name, default)` reads any guide field by its `program_fields` name (for example
  `series_crid`, `program_crid`), and `Program.fields` lists them.
- `Program.series_crid`, `program_crid` and `episode_id`.
- `Channel.number` (the channel number the box shows), `dvb_triplet` with `original_network_id`,
  `transport_stream_id`, `service_id` and `multiplex` (channels on one multiplex share a tuner; the service
  id is the programme number in the stream's PAT), `is_primary`, `is_visible`, `regions` and `logo_url(w, h)`.
- `Recording.epg_program_id`, `series_crid`, `program_crid`, `flags`, `channel_name`, `channel_number` and
  `parental_level`; `Series.channel_name`, `channel_number`, `episodes_to_keep`, `seasons` and `pinned`.
- `FetchTvBox.refresh_future_recordings(timeout)` and `refresh_series(timeout)` request the box's scheduled
  list or series tags and wait for the reply (the cached lists can go stale).
  `FetchTvMessageHandler.send_series_tag_list()` sends the request.
- Unknown message types are logged with their data.
- Known message types without special handling (for example `RECORD_PROGRAM_FAILURE`) pass their data on
  to subscribers instead of an empty message.

### Fixed
- Guide programmes are read by field name from `__meta__.program_fields` instead of by position.
  `Program(row, synopses)` without a field list still uses the old order. The guide's `program_id` field
  remains `Program.epg_program_id` and its `id` field remains `Program.program_id`.
- `Program` hashing no longer fails when episode title or numbers are null or not strings, and
  `find_program` tolerates a null title or episode title.
- `SERIES_TAG_SET` for a series that is already known replaces it instead of adding a duplicate.
- `RECORDINGS_UPDATE` batches are processed update by update, each producing an event. Previously only the
  first and last updates were read, so a batch that mixed series tag and recording updates (as the box
  sends when a series is tagged or cancelled) raised `KeyError: 'recording'`, and an episode cancelled
  along with its series stayed in `recordings.future`. Series updates other than set/cancel (for example
  `SERIES_TAG_MODIFIED`) refresh a known series in place; later recording updates (for example
  `RECORDING_START_END_ADJUSTED`) refresh a future recording.

## 0.6.0 (2026-12-17)

### Fixed
- An unknown websocket message type no longer raises `KeyError` in `FetchTvBox.process_message`; it is
  reported to subscribers as `MessageType.UNKNOWN` / `MessageTypeIn.UNKNOWN`.
- `RECORDINGS_UPDATE` handling no longer raises `IndexError`/`KeyError` for an unknown cancelled series,
  an empty update list or a stopped/cancelled recording that was not in the future list.
- Malformed websocket messages (bad JSON, missing `frag`, `message` or `sender`) are logged and ignored.
- The websocket now reconnects after any failed send (not only `WebSocketConnectionClosedException`),
  a failing keep-alive ping no longer ends the keep-alive loop, and `connect()` can be called safely twice.
- `FetchTV.login()` called twice no longer starts a second EPG thread and websocket.
- The EPG refresh no longer runs on the websocket thread (it could block pings for up to 35 seconds when
  a box was found), no longer iterates the box list while it is changing, and tolerates incomplete responses.
- EPG reads (`get_epg`, `get_program`, `find_program`) are done under the lock and work before the first
  EPG load.
- Subscriber callbacks: a bare `except:` that also swallowed `SystemExit`/`KeyboardInterrupt` is now
  `except Exception`.
- Message ids are unique even when several messages are sent in the same millisecond.
- `send_keycode("")` raises `ValueError` instead of `IndexError`.
- A box JSON missing `state`, `storageInfo`, `dvbChannels` or `activeRecordings` can be created.

### Changed
- Background threads are daemon threads and stop promptly on `close()` (the hourly EPG wait is interruptible).
- `FetchTV.get_boxes()` and `FetchTV.messages` return snapshots rather than the internal containers.
- `FetchTV.login()` while already logged in logs a warning and returns `True`.
- JSONPath expressions are parsed once rather than on every property access.
- The build requires `setuptools>=68` instead of exactly `80.9.0`.

### Tests
- 98 offline tests (previously 4) covering the JSON objects, message processing, message handler,
  websocket handler, EPG and login; offline branch coverage is 96% (previously 53%).
- The live tests no longer contain a personal terminal id and no longer configure logging on import.
