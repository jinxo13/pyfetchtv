# Changelog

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
