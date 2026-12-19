import unittest
from unittest.mock import patch

import requests

from pyfetchtv.api import fetchtv as fetchtv_module
from pyfetchtv.api.fetchtv import DEFAULT_DEVICE_ID, FetchTV, new_device_id


@patch("requests.Session.request")
class LoginTests(unittest.TestCase):
    def test_rejection_and_cleanup(self, request):
        request.return_value.status_code = 200
        request.return_value.json.return_value = {"__meta__": {"error": "ERR_SUSPENDED"}}
        with FetchTV() as client, self.assertLogs(fetchtv_module.logger, "ERROR"):
            self.assertFalse(client.login("example", "test"))
            self.assertEqual(client.login_error, "ERR_SUSPENDED")
            self.assertFalse(client.is_connected)
        request.assert_called_once()
        self.assertEqual(request.call_args.kwargs["timeout"], (5, 30))

    def test_bad_responses(self, request):
        request.return_value.status_code = 200
        request.return_value.json.return_value = {}
        with FetchTV() as client, self.assertLogs(fetchtv_module.logger, "ERROR"):
            self.assertFalse(client.login("example", "test"))
            self.assertEqual(client.login_error, "INVALID_RESPONSE")
            request.return_value.status_code = 404
            self.assertFalse(client.login("example", "test"))
            self.assertEqual(client.login_error, "HTTP_404")
            request.side_effect = requests.Timeout()
            self.assertFalse(client.login("example", "test"))
            self.assertEqual(client.login_error, "TIMEOUT")

    def test_success(self, request):
        request.return_value.status_code = 200
        request.return_value.json.return_value = {"__meta__": {"error": None}, "terminals": []}
        with patch("pyfetchtv.api.fetchtv.FetchTvMessageHandler") as handler, \
                patch.object(FetchTV, "_FetchTV__update_epg_periodic"), FetchTV() as client:
            client._FetchTV__session.cookies.set("auth", "example")
            self.assertTrue(client.login("example", "test"))
            self.assertTrue(client.is_connected)
            handler.return_value.connect.assert_called_once()
        self.assertFalse(client.is_connected)


@patch("requests.Session.request")
class DeviceIdTests(unittest.TestCase):
    def sent_device_id(self, request, client):
        request.return_value.status_code = 200
        request.return_value.json.return_value = {"__meta__": {"error": "ERR_SUSPENDED"}}
        with self.assertLogs(fetchtv_module.logger, "ERROR"):
            client.login("example", "test")
        return request.call_args.kwargs["headers"]["X-FTV-DeviceID"]

    def test_the_default_is_unchanged(self, request):
        with FetchTV() as client:
            self.assertEqual(client.device_id, DEFAULT_DEVICE_ID)
            self.assertEqual(self.sent_device_id(request, client), "xxxx")

    def test_a_given_device_id_is_sent(self, request):
        with FetchTV(device_id=" 0123456789abcdef ") as client:
            self.assertEqual(self.sent_device_id(request, client), "0123456789abcdef")
        self.assertEqual(fetchtv_module.STANDARD_HEADERS["X-FTV-DeviceID"], "xxxx", "the shared headers stay as they were")

    def test_an_empty_device_id_is_refused(self, _request):
        for bad in ("", "  ", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                FetchTV(device_id=bad)

    def test_new_device_ids(self, _request):
        first, second = new_device_id(), new_device_id()
        self.assertRegex(first, r"^[0-9a-f]{16}$")
        self.assertNotEqual(first, second)
