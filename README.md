# pyfetchtv

An unofficial Python client for Fetch TV set-top boxes. **Not affiliated with, endorsed by or supported by Fetch
TV.** It uses the same unpublished service as Fetch's own apps, which may change at any time without notice, and
it needs your own Fetch account (activation code and PIN). Use it at your own risk.

Requires **Python 3.12 or newer**.

## Description
Connects to the FetchTV ecosystem allowing:
- Sending commands to a Fetch Box
- Recording free-to-air (FTA) programs
- Listing and deleting recordings

The API retrieves and maintains the FetchTV data locally.
The primary classes are:
* **FetchTV** - Primary object to interact with FetchTV
  * Login with activation code and PIN
  * Access a FetchTV Box
  * Access the Electronic Program Guide (EPG)
  * Subscribe a callback for events

* **FetchTvBox** - Represents a FetchTV box, allowing checking state and calling functions.
  * Use `client.get_boxes()` for all boxes or `client.get_box(terminal_id)` for one box.
  * Send Remote Key (Play, Pause, etc...)
  * Record/Cancel a program
  * List/delete recordings
  * Record/Cancel a series

## Installation

In your virtual environment, install it from [PyPI](https://pypi.org/project/pyfetchtv/):

```sh
python -m pip install pyfetchtv
```

Or from a checkout, from the repository root: `python -m pip install .`

## Set up a client ID

Give each client on the same Fetch account its own ID. Clients that share an ID can disconnect
each other. Generate an ID once per client and save it in that client's configuration as
`FETCHTV_CLIENT_ID`. Reuse it across restarts.

```sh
python -c "from pyfetchtv.api.fetchtv import new_device_id; print(new_device_id())"
```

## List your boxes

Set the `FETCHTV_CLIENT_ID`, `ACTIVATION_CODE` and `PIN` environment variables.
Pass the client ID as `device_id` when creating the client. Fetch receives it at login.
Box discovery happens asynchronously, so the example waits up to ten seconds.
The context manager closes the client even if login fails.

```python
import os
import time

from pyfetchtv.api.fetchtv import FetchTV

with FetchTV(device_id=os.environ["FETCHTV_CLIENT_ID"]) as client:
    if not client.login(os.environ["ACTIVATION_CODE"], os.environ["PIN"]):
        raise SystemExit(f"FetchTV login failed ({client.login_error})")

    for _ in range(10):
        if client.get_boxes():
            break
        time.sleep(1)

    boxes = client.get_boxes().copy()
    if not boxes:
        raise SystemExit("No boxes found. Check that your FetchTV box is online.")

    print(client.account.software_version, client.account.firmware_version)
    for terminal_id, box in boxes.items():
        print(terminal_id, box.label, box.sui_version, box.api_version)
```

`login()` returns `False` on failure. Check `client.login_error` for an API error
code, an HTTP status such as `HTTP_401`, or `TIMEOUT`, `NETWORK_ERROR` or
`INVALID_RESPONSE`. API requests use a 5-second connection timeout and a
30-second read timeout.

Fetch supplies the account software and firmware release at login. These values
do not confirm which firmware is running on any particular box. Each box reports
its own user interface (`sui_version`) and API (`api_version`) versions.
Missing versions return `None` and are omitted from `to_dict()`.

## Tests

From the repository root, install the test dependencies and run the offline suite.

```sh
python -m pip install -r requirements.txt
python -m unittest discover
```

The offline tests use synthetic data (`pyfetchtv/tests/fixtures.py`) and a fake websocket, so they need
no account or network. To measure branch coverage:

```sh
python -m pip install coverage
coverage run --branch --source=pyfetchtv --omit="*/tests/*" -m unittest discover
coverage report -m
```

The repository holds only these offline tests. Tests and scripts run against a real account or box, to explore
its behaviour, are kept out of it.

## Releasing

Releases are published to PyPI by `.github/workflows/publish.yml` with trusted publishing, so no token is stored.

1. Raise `__version__` in `pyfetchtv/_version.py` and add a section to `CHANGELOG.md`.
2. Merge the changes to `main`.
3. Create a GitHub release with the tag `vX.Y.Z`. The workflow refuses a tag that does not match the version.

The workflow runs the tests, builds the package, checks it with twine and uploads it to PyPI. For a trial, run the
workflow by hand from the Actions tab: it uploads to TestPyPI, which accepts each version only once. The one-off
setup is described in the comment at the top of the workflow.

## Playback and recording controls

**This example changes playback, starts and cancels a recording, and deletes
matching recordings, including any existing recordings with the same program ID.**

To use it, indent the following code inside the `with` block after listing the
boxes. Replace the placeholder with the terminal ID of the box you want to control.

```python
import logging
import pprint

from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_box_interface import RecordProgramParameters
from pyfetchtv.api.json_objects.set_top_box import PlayState

terminal_id = "YOUR_TERMINAL_ID"
if terminal_id not in boxes:
    raise SystemExit("Unknown terminal ID")

CMD_DELAY = 5
pp = pprint.PrettyPrinter(indent=2)

# Turn on
box = client.get_box(terminal_id)
if box.state.play_state == PlayState.IDLE:
    print(f'\n--> Turning {box.label} on.')
    box.send_key(RemoteKey.Power)
    time.sleep(CMD_DELAY)

# Pause
print(f'\n--> Pause')
box.send_key(RemoteKey.PlayPause)
time.sleep(CMD_DELAY)

# Play
print(f'\n--> Play')
box.send_key(RemoteKey.PlayPause)
time.sleep(CMD_DELAY)

# Stop (goes back to live TV)
print(f'\n--> Stop')
box.send_key(RemoteKey.Stop)
time.sleep(CMD_DELAY)

# Retrieve current program
program = box.get_current_program()
if not program:
    logging.error(f'No current program TV found on FetchTV box {box.label}.')
    raise SystemExit(1)

print(f'\n--> Current program')
print(program.to_dict())

# Record current program
print(f'\n--> Record current program')
box.record_program(RecordProgramParameters(
    channel_id=box.state.channel_id,
    program_id=program.program_id,
    epg_program_id=program.epg_program_id))
time.sleep(CMD_DELAY)

# List scheduled recordings
print(f'\n--> Recordings...')
pp.pprint([rec.name for rec in box.recordings.future.values()])

# Cancel recording
print(f'\n--> Cancel recording')
box.cancel_recording(program.program_id)
time.sleep(CMD_DELAY)

# List stored recording
print(f'\n--> Stored recording')
pp.pprint([rec.dlna_url for rec in box.recordings.items.values() if rec.program_id == program.program_id
           and not rec.pending_delete])

# Delete recording
print(f'\n--> Delete recording')
recording_ids = [rec.id for rec in box.recordings.items.values()
                 if rec.program_id == program.program_id and not rec.pending_delete]
box.delete_recordings(recording_ids)
time.sleep(CMD_DELAY)
```

## Dropped connections

A successful `login()` starts the message socket in the background. `is_connected` stays true for the
logged-in session until `close()`. Use `is_socket_connected` to check whether the socket is open right now.
If the first connection fails, the client retries automatically with increasing delays up to 60 seconds.
Closing the client stops retries. Messages from replaced sockets are ignored.

The message connection to Fetch drops from time to time and reconnects by itself, usually within a second: as
soon as the socket closes (waiting longer between attempts while they keep failing), when a send fails, and when
nothing at all has been received for `2 * ping_sec + 15` seconds (a connection that still sends but no longer
receives). What happens meanwhile:

- A command sent while the connection is down is not sent, and not sent later either. Each command
  (`record_program`, `cancel_recording`, `delete_recordings`, `send_key`, ...) returns `False` when that happens,
  so an app can say so at once. `True` means only that the message left: a connection that has failed unnoticed
  can still lose it. Confirm a change from the box's messages or from `box.recordings`, not from the return value.
- What the box reports while the connection is down is lost. After every reconnect pyfetchtv asks each box for
  its whole state. The box object stays the same (`get_box` returns the object it always did, and its
  `recordings` lists and dicts are updated in place), and what changed since the last state is published to
  subscribers as the messages the box would have sent: `RECORD_PROGRAM_STOP`, `RECORD_PROGRAM_CANCEL`,
  `RECORD_PROGRAM_SUCCESS`, `RECORD_PROGRAM_START`, `RECORDINGS_DELETE`, `RECORDINGS_UPDATE` (a recording made
  entirely while away), `SERIES_ADDED` and `SERIES_CANCELLED`, followed by `BOX_FOUND`. A cancel the box carried
  out while the connection was down therefore still arrives as a `RECORD_PROGRAM_CANCEL`.
- Every published message has a `sequence` number, one more than the message before it. `client.messages` keeps
  the newest 100, so a reader that remembers the last number it saw can tell when it has missed some and should
  read the whole state again.
