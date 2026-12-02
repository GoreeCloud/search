import io
import json
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from search import library_readiness, readiness, searxng_target, web, web_readiness


class BackendReadiness(unittest.TestCase):
    def test_library_uses_fixed_public_search_and_scoped_key(self):
        with patch.dict("os.environ", {"MEILI_URL": "http://127.0.0.1:7700",
                                      "MEILI_SEARCH_KEY": "local-index-test-key"}, clear=True):
            with patch("search.request_json", return_value={"hits": [{}]}) as request:
                self.assertEqual(library_readiness(), "reachable")
                request.assert_called_once_with(
                    "http://127.0.0.1:7700/indexes/public_documents/search",
                    {"q": "", "limit": 1, "attributesToRetrieve": []},
                    {"Authorization": "Bearer local-index-test-key"})
            for status, expected in [(401, "denied"), (403, "denied"),
                                     (404, "not_configured"), (503, "unavailable")]:
                with self.subTest(status=status), patch("search.request_json", side_effect=
                        urllib.error.HTTPError("http://fixture", status, "", {}, io.BytesIO())):
                    self.assertEqual(library_readiness(), expected)
            with patch("search.request_json", return_value={"status": "available"}):
                self.assertEqual(library_readiness(), "unavailable")
        with patch.dict("os.environ", {}, clear=True), patch("search.request_json") as request:
            self.assertEqual(library_readiness(), "not_configured")
            request.assert_not_called()

    def test_searxng_credential_sent_only_to_tls_routes(self):
        token = "synthetic-provider-credential-test-00001"
        env = {"SEARXNG_URL": "https://search.example.invalid",
               "SEARXNG_SERVICE_TOKEN": token, "SEARCH_API_KEY": "example-preview-key"}
        response = MagicMock()
        response.status = 200
        response.read.return_value = json.dumps({"results": []}).encode()
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        with patch.dict("os.environ", env, clear=True), patch("search.OPENER", opener):
            self.assertEqual(web_readiness(), "reachable")
            self.assertEqual(web("synthetic", "web", 2, 1), ([], False))
        requests = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual([r.full_url for r in requests],
                         ["https://search.example.invalid/healthz", "https://search.example.invalid/search"])
        self.assertEqual([r.get_method() for r in requests], ["GET", "POST"])
        self.assertIsNone(requests[0].data)
        self.assertTrue(all(r.get_header("Authorization") == "Bearer " + token for r in requests))
        for override in [{"SEARXNG_URL": "http://127.0.0.1:8080"},
                         {"SEARCH_API_KEY": token}, {"MEILI_SEARCH_KEY": token},
                         {"SEARXNG_SERVICE_TOKEN": "invalid\ncredential"}]:
            with self.subTest(field=next(iter(override))), patch.dict(
                    "os.environ", env | override, clear=True), patch("search.OPENER") as blocked:
                with self.assertRaises(ValueError):
                    searxng_target()
                self.assertEqual(web_readiness(), "unavailable")
                blocked.open.assert_not_called()

    def test_readiness_keeps_source_states_independent(self):
        with patch("search.web_readiness", return_value="denied"), patch(
                "search.library_readiness", return_value="reachable"):
            self.assertEqual(readiness(), {"web": "denied", "library": "reachable"})
