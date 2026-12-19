import threading
import unittest
from unittest.mock import MagicMock, patch

import requests

from pyfetchtv.api import fetchtv as fetchtv_module
from pyfetchtv.api.fetchtv import FetchTV
from pyfetchtv.api.fetchtv_interface import SubscriberMessage
from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.json_objects.channel import Channel
from pyfetchtv.tests import fixtures

WAIT = 5


def response(payload=None, status=200):
    result = MagicMock()
    result.status_code = status
    result.json.return_value = payload
    return result


def routed(**routes):
    """A fake Session.request answering by URL substring"""
    def request(method, url, **kwargs):
        for key, value in routes.items():
            if key in url:
                return value
        raise AssertionError(f"unexpected request {url}")
    return request


def client_with_box(epg=None):
    client = FetchTV()
    client._FetchTV__set_top_boxes[fixtures.TERMINAL_ID] = MagicMock(
        dvb_channels={"10": Channel(fixtures.channel_json("10", 500)), "11": Channel(fixtures.channel_json("11", 501))})
    if epg is not None:
        client._FetchTV__epg = epg
    return client


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.client = FetchTV()
        self.addCleanup(self.client.close)

    def request(self, **kwargs):
        with patch.object(self.client._FetchTV__session, "request", **kwargs) as request:
            result = self.client._FetchTV__request("get thing", "https://example.invalid/x", {"a": 1})
        return result, request

    def test_get_and_post(self):
        payload = {"__meta__": {"error": None}}
        result, request = self.request(return_value=response(payload))
        self.assertEqual(result, payload)
        self.assertEqual(request.call_args.args[0], "GET")
        with patch.object(self.client._FetchTV__session, "request", return_value=response(payload)) as request:
            self.client._FetchTV__request("login", "https://example.invalid/x", {}, {"pin": "1"})
        self.assertEqual(request.call_args.args[0], "POST")
        self.assertEqual(request.call_args.kwargs["data"], {"pin": "1"})

    def test_errors_return_none(self):
        cases = {
            "http": (response({}, 500), None),
            "api error": (response({"__meta__": {"error": "ERR_X"}}), None),
            "not json": (response(None), ValueError("no json")),
            "timeout": (None, requests.Timeout()),
            "network": (None, requests.ConnectionError()),
        }
        for name, (reply, error) in cases.items():
            with self.subTest(name):
                if error is not None and reply is not None:
                    reply.json.side_effect = error
                kwargs = {"side_effect": error} if reply is None else {"return_value": reply}
                with self.assertLogs(fetchtv_module.logger, "ERROR"):
                    result, _ = self.request(**kwargs)
                self.assertIsNone(result)

    def test_login_errors_are_recorded(self):
        with patch.object(self.client._FetchTV__session, "request", side_effect=requests.ConnectionError()), \
                self.assertLogs(fetchtv_module.logger, "ERROR"):
            self.assertFalse(self.client.login("code", "pin"))
        self.assertEqual(self.client.login_error, "NETWORK_ERROR")

    def test_login_without_a_cookie_or_terminals_fails(self):
        with patch.object(self.client._FetchTV__session, "request",
                          return_value=response({"__meta__": {"error": None}})):
            self.assertFalse(self.client.login("code", "pin"))
        self.assertEqual(self.client.login_error, "INVALID_RESPONSE")


class LoginTests(unittest.TestCase):
    def logged_in_client(self):
        client = FetchTV()
        self.addCleanup(client.close)
        request = routed(**{"authenticate": response({"__meta__": {"error": None},
                                                    "terminals": [{"id": "t1", "friendly_name": "Lounge"}]})})
        client._FetchTV__session.cookies.set("auth", "secret")
        patches = [patch.object(client._FetchTV__session, "request", request),
                   patch.object(client, "_FetchTV__message_handler"),
                   patch.object(client, "_FetchTV__update_epg")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return client

    def test_login_connects_once(self):
        client = self.logged_in_client()
        with patch.object(fetchtv_module, "URL_AUTHENTICATE", "https://example.invalid/authenticate"):
            self.assertTrue(client.login("code", "pin"))
            handler = client._FetchTV__message_handler
            self.assertEqual(handler.connect.call_args.kwargs["cookie"], "auth=secret")
            self.assertEqual(client.account.terminals["t1"].friendly_name, "Lounge")
            first_thread = client._FetchTV__epg_thread
            with self.assertLogs(fetchtv_module.logger, "WARNING"):
                self.assertTrue(client.login("code", "pin"))  # no second EPG thread or websocket
            handler.connect.assert_called_once()
            self.assertIs(client._FetchTV__epg_thread, first_thread)

    def test_close_stops_the_epg_thread_promptly(self):
        client = self.logged_in_client()
        with patch.object(fetchtv_module, "URL_AUTHENTICATE", "https://example.invalid/authenticate"):
            client.login("code", "pin")
        thread = client._FetchTV__epg_thread
        client.close()
        self.assertFalse(thread.is_alive())
        self.assertFalse(client.is_connected)
        self.assertTrue(thread.daemon)

    def test_close_without_login(self):
        client = FetchTV()
        client.close()
        self.assertFalse(client.is_connected)

    def test_messages_come_from_the_handler(self):
        client = self.logged_in_client()
        self.assertIs(client.messages, client._FetchTV__message_handler.messages)


class BoxTests(unittest.TestCase):
    def test_set_box_does_not_block_on_the_epg_update(self):
        client = FetchTV()
        started, release = threading.Event(), threading.Event()

        def slow_update():
            started.set()
            release.wait(WAIT)

        with patch.object(client, "_FetchTV__update_epg", slow_update), \
                patch.object(fetchtv_module, "FetchTvBox") as box:
            caller = threading.Thread(target=client.set_box, args=("t1", {"a": 1}), daemon=True)
            caller.start()
            caller.join(1)
            blocked = caller.is_alive()
            release.set()
            caller.join(WAIT)
            self.assertFalse(blocked, "set_box waited for the EPG update")
            self.assertTrue(started.wait(WAIT))
        box.assert_called_once()
        self.assertIs(client.get_box("t1"), box.return_value)
        self.assertIsNone(client.get_box("other"))

    def test_a_known_box_stays_the_same_object(self):
        client = FetchTV()
        with patch.object(client, "_FetchTV__update_epg", lambda: None), \
                patch.object(fetchtv_module, "FetchTvBox") as box:
            client.set_box("t1", {"a": 1})
            client.set_box("t1", {"a": 2})  # its state again, after a reconnect: processing it updates the box
        box.assert_called_once()
        self.assertIs(client.get_box("t1"), box.return_value)

    def test_get_boxes_is_a_snapshot(self):
        client = client_with_box()
        boxes = client.get_boxes()
        boxes.clear()
        self.assertEqual(len(client.get_boxes()), 1)


class SubscriberTests(unittest.TestCase):
    def message(self):
        return SubscriberMessage(1, {}, MessageType.BOX, MessageTypeIn.BOX_FOUND, "t")

    def test_publish_reaches_subscribers_and_survives_failures(self):
        client = FetchTV()
        received, done = [], threading.Event()
        client.add_subscriber("bad", MagicMock(side_effect=RuntimeError("boom")))
        client.add_subscriber("good", lambda msg: (received.append(msg), done.set()))
        client.add_subscriber("removed", MagicMock(side_effect=AssertionError("removed")))
        client.remove_subscriber("removed")
        client.remove_subscriber("never added")
        with self.assertLogs(fetchtv_module.logger, "ERROR"):
            client.publish_to_subscribers(self.message())
            self.assertTrue(done.wait(WAIT))
            # the "bad" subscriber is called first, so its failure is logged before "good" runs
        self.assertEqual(len(received), 1)

    def test_a_keyboard_interrupt_style_base_exception_is_not_swallowed(self):
        # The old bare 'except:' also swallowed SystemExit and KeyboardInterrupt
        client = FetchTV()
        client.add_subscriber("exit", MagicMock(side_effect=SystemExit))
        with self.assertRaises(SystemExit):
            client._FetchTV__publish_runnable(self.message())


class EpgTests(unittest.TestCase):
    def test_update_loads_channels_and_guide(self):
        client = client_with_box()
        request = lambda method, url, **kw: (calls.append((url, kw)) or
                                             response(fixtures.EPG_CHANNELS_JSON if url == fetchtv_module.URL_EPG_CHANNELS
                                                      else fixtures.epg_json()))
        calls = []
        with patch.object(client._FetchTV__session, "request", request):
            client._FetchTV__update_epg()
        self.assertEqual(set(client.epg_channels), {"500"})
        self.assertEqual(client.epg_regions["1"].location, "Adelaide")
        self.assertEqual(client.epg["synopses"], {"1": "A synopsis"})
        params = calls[-1][1]["params"]
        self.assertEqual(set(params["channel_ids"].split(",")), {"500", "501"})

    def test_update_failures_are_contained(self):
        client = client_with_box()
        with patch.object(client._FetchTV__session, "request", side_effect=requests.ConnectionError()), \
                self.assertLogs(fetchtv_module.logger, "ERROR"):
            client._FetchTV__update_epg()  # no EPG channels: logs and returns
        self.assertEqual(client.epg, {})
        # a response without the expected sections must not kill the thread
        with patch.object(client._FetchTV__session, "request",
                          return_value=response({"__meta__": {"error": None}})):
            client._FetchTV__load_epg()  # nothing to load, and no KeyError
        self.assertEqual(client.epg_channels, {})

    def test_update_without_boxes_does_not_request_the_guide(self):
        client = FetchTV()
        calls = []
        reply = lambda method, url, **kw: calls.append(url) or response(fixtures.EPG_CHANNELS_JSON)
        with patch.object(client._FetchTV__session, "request", reply):
            client._FetchTV__update_epg()
        self.assertEqual(calls, [fetchtv_module.URL_EPG_CHANNELS])

    def test_update_survives_an_unexpected_error(self):
        client = client_with_box()
        with patch.object(client, "_FetchTV__load_epg", side_effect=RuntimeError("boom")), \
                self.assertLogs(fetchtv_module.logger, "ERROR"):
            client._FetchTV__update_epg()

    def test_failed_guide_request_keeps_the_old_guide(self):
        client = client_with_box(fixtures.epg_json())
        client._FetchTV__epg_channels = {"500": object()}
        with patch.object(client._FetchTV__session, "request", return_value=response({}, 500)), \
                self.assertLogs(fetchtv_module.logger, "ERROR"):
            client._FetchTV__update_epg()
        self.assertIn("channels", client.epg)

    def test_periodic_update_waits_between_updates_and_close_interrupts_the_wait(self):
        client = FetchTV()
        client._FetchTV__connected = True
        with patch.object(client, "_FetchTV__update_epg") as update:
            thread = threading.Thread(target=client._FetchTV__update_epg_periodic, daemon=True)
            thread.start()
            threading.Event().wait(0.2)
            self.assertEqual(update.call_count, 1)  # then waiting for the hour to pass
            client.close()
            thread.join(WAIT)
        self.assertFalse(thread.is_alive())

    def test_periodic_update_repeats(self):
        client = FetchTV()
        client._FetchTV__connected = True
        with patch.object(client, "_FetchTV__update_epg") as update, \
                patch.object(fetchtv_module, "EPG_REFRESH_SEC", 0.01):
            thread = threading.Thread(target=client._FetchTV__update_epg_periodic, daemon=True)
            thread.start()
            pause = threading.Event()
            while update.call_count < 3 and not pause.wait(0.01):
                pass
            client.close()
            thread.join(WAIT)
        self.assertFalse(thread.is_alive())
        self.assertGreaterEqual(update.call_count, 3)


class GuideQueryTests(unittest.TestCase):
    def setUp(self):
        self.client = FetchTV()
        self.client._FetchTV__epg = fixtures.epg_json()

    def test_get_epg_filters_by_date(self):
        result = self.client.get_epg(for_date=_Date(0.0))
        self.assertEqual({k: [p.program_id for p in v] for k, v in result.items()},
                         {"500": ["p1", "p2"], "501": ["p3"]})
        self.assertEqual(result["500"][0].synopsis, "A synopsis")
        self.assertEqual(self.client.get_epg(for_date=_Date(10_000.0)), {"500": [], "501": []})

    def test_empty_guide(self):
        client = FetchTV()
        self.assertEqual(client.get_epg(), {})
        self.assertEqual(client.find_program("news"), [])
        with self.assertLogs(fetchtv_module.logger, "ERROR"):
            self.assertIsNone(client.get_program(Channel(fixtures.channel_json("10", 500)), 1500))

    def test_get_program(self):
        channel = Channel(fixtures.channel_json("10", 500))
        self.assertEqual(self.client.get_program(channel, 1500).program_id, "p1")
        self.assertIsNone(self.client.get_program(channel, 99999))
        with self.assertLogs(fetchtv_module.logger, "ERROR"):
            self.assertIsNone(self.client.get_program(Channel(fixtures.channel_json("9", 999)), 1500))

    def test_find_program_groups_matches_and_sorts_by_score(self):
        results = self.client.find_program("News")
        news = results[0]
        self.assertEqual(news["program"].title, "News")
        self.assertEqual(sorted(news["epg_channels"]), ["500", "501"])
        self.assertEqual(len(news["program_ids"]), 2)
        self.assertEqual([r["match"] for r in results], sorted((r["match"] for r in results), reverse=True))
        self.assertEqual(self.client.find_program("zzzzzzzz"), [])


class GuideQueryReorderedFieldsTests(GuideQueryTests):
    """The same queries when the guide sends its fields in another order: they are read by name"""

    def setUp(self):
        self.client = FetchTV()
        self.client._FetchTV__epg = fixtures.epg_json(reversed(fixtures.LIVE_PROGRAM_FIELDS))

    def test_programs_carry_the_guide_field_names(self):
        program = self.client.get_program(Channel(fixtures.channel_json("10", 500)), 1500)
        self.assertEqual((program.program_id, program.epg_program_id), ("p1", "EP1"))
        self.assertEqual(program.get("series_crid"), "crid://s/1")
        program = self.client.get_epg(for_date=_Date(0.0))["500"][1]
        self.assertEqual((program.title, program.episode_title), ("Hunted", "Chase"))

    def test_find_program_tolerates_a_null_episode_title(self):
        fields = self.client.epg["__meta__"]["program_fields"]
        self.client.epg["channels"]["501"][0][fields.index("episode_title")] = None
        self.assertEqual(self.client.find_program("News")[0]["program"].title, "News")


class _Date:
    """A minimal datetime stand-in: timestamp() in seconds, plus timedelta arithmetic"""

    def __init__(self, seconds):
        self.seconds = seconds

    def timestamp(self):
        return self.seconds

    def __add__(self, delta):
        return _Date(self.seconds + delta.total_seconds())
