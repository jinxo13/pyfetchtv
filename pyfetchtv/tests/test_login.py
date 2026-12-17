import unittest
from unittest.mock import patch

import requests

from pyfetchtv.api import fetchtv as fetchtv_module
from pyfetchtv.api.fetchtv import FetchTV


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
