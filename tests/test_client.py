"""
Tests for NextSMSClient — is_healthy, _handle_response, context manager.
"""

import pytest
from unittest.mock import Mock, patch
from requests import Response

from nextsms import NextSMS, NextSMSResponse
from nextsms.exceptions import (
    NextSMSAuthenticationError,
    NextSMSInsufficientBalanceError,
    NextSMSRateLimitError,
    NextSMSServerError,
    NextSMSAPIError,
)

# client.py imports PooledHTTPClient into its own namespace, so patch there.
PATCH_TARGET = "nextsms.client.PooledHTTPClient"


def _make_response(status_code: int, json_data: dict = None, text: str = "") -> Mock:
    resp = Mock(spec=Response)
    resp.status_code = status_code
    resp.text = text
    if json_data is not None:
        resp.json.return_value = json_data
    else:
        resp.json.side_effect = ValueError("no json")
    return resp


class TestIsHealthy:
    def test_returns_true_on_200(self):
        with patch(PATCH_TARGET) as cls:
            instance = Mock()
            instance.request.return_value = _make_response(200, {})
            cls.return_value = instance

            client = NextSMS(username="u", password="p")
            assert client.is_healthy() is True

    def test_returns_false_on_401(self):
        with patch(PATCH_TARGET) as cls:
            instance = Mock()
            instance.request.return_value = _make_response(401, {})
            cls.return_value = instance

            client = NextSMS(username="u", password="p")
            assert client.is_healthy() is False

    def test_returns_false_on_exception(self):
        with patch(PATCH_TARGET) as cls:
            instance = Mock()
            instance.request.side_effect = Exception("network down")
            cls.return_value = instance

            client = NextSMS(username="u", password="p")
            assert client.is_healthy() is False


class TestHandleResponse:
    def setup_method(self):
        with patch(PATCH_TARGET):
            self.client = NextSMS(username="u", password="p")

    def test_200_returns_nextsms_response(self):
        resp = _make_response(200, {"message": "OK", "message_id": "abc"})
        result = self.client._handle_response(resp)
        assert isinstance(result, NextSMSResponse)
        assert result.success is True
        assert result.data["message_id"] == "abc"

    def test_401_raises_auth_error(self):
        resp = _make_response(401, {"message": "Unauthorized"})
        with pytest.raises(NextSMSAuthenticationError):
            self.client._handle_response(resp)

    def test_402_raises_insufficient_balance(self):
        resp = _make_response(402, {"code": "INSUFFICIENT_BALANCE", "message": "No credits"})
        with pytest.raises(NextSMSInsufficientBalanceError):
            self.client._handle_response(resp)

    def test_429_raises_rate_limit(self):
        resp = _make_response(429, {"code": "RATE_LIMITED", "message": "Slow down"})
        with pytest.raises(NextSMSRateLimitError):
            self.client._handle_response(resp)

    def test_500_raises_server_error(self):
        resp = _make_response(500, {"message": "Internal error"})
        with pytest.raises(NextSMSServerError):
            self.client._handle_response(resp)

    def test_400_api_error_code(self):
        resp = _make_response(400, {"code": "EMPTY_MESSAGE", "message": "No message"})
        with pytest.raises(NextSMSAPIError) as exc_info:
            self.client._handle_response(resp)
        assert exc_info.value.code == "EMPTY_MESSAGE"

    def test_nextsms_response_bool_true(self):
        r = NextSMSResponse(success=True, status_code=200, message="OK")
        assert bool(r) is True

    def test_nextsms_response_bool_false(self):
        r = NextSMSResponse(success=False, status_code=400, message="Bad")
        assert bool(r) is False


class TestContextManager:
    def test_context_manager_calls_close(self):
        with patch(PATCH_TARGET) as cls:
            instance = Mock()
            cls.return_value = instance

            with NextSMS(username="u", password="p"):
                pass

            instance.close.assert_called_once()


class TestTestMode:
    def test_test_mode_sends_to_test_path_on_live_host(self):
        from nextsms.utils.http_client import BASE_URL
        with patch(PATCH_TARGET) as cls:
            cls.return_value = Mock()
            c = NextSMS(username="u", password="p", test_mode=True)
            _, init_kwargs = cls.call_args
            assert init_kwargs.get("base_url") == BASE_URL
        assert c._send_path("single") == "api/sms/v1/test/text/single"
        assert c._send_path("single", test=False) == "api/sms/v1/text/single"
        assert c._read_path("logs") == "api/sms/v1/logs"

    def test_live_mode_uses_live_url(self):
        from nextsms.utils.http_client import BASE_URL
        with patch(PATCH_TARGET) as cls:
            cls.return_value = Mock()
            NextSMS(username="u", password="p", test_mode=False)
            _, init_kwargs = cls.call_args
            assert init_kwargs.get("base_url") == BASE_URL


class TestAuthAndVersion:
    def _make(self, **kw):
        with patch(PATCH_TARGET) as cls:
            cls.return_value = Mock()
            c = NextSMS(**kw)
            return c, cls.call_args[1]

    def test_token_selects_v2_and_passes_token(self):
        c, init = self._make(api_token="tok")
        assert c.api_version == "v2"
        assert init["api_token"] == "tok"
        assert c._send_path("single") == "api/sms/v2/text/single"
        assert c._send_path("multi", "mobile", test=True) == "api/mobile/v2/test/text/multi"
        assert c._read_path("balance") == "api/v2/balance"
        assert c._read_path("reports") == "api/v2/reports"

    def test_username_password_selects_v1(self):
        c, init = self._make(username="u", password="p")
        assert c.api_version == "v1"
        assert init["api_token"] is None
        assert c._read_path("balance") == "api/sms/v1/balance"

    def test_no_credentials_raises(self):
        from nextsms.exceptions import NextSMSValidationError
        with pytest.raises(NextSMSValidationError):
            self._make(username="u")

    def test_v1_with_token_raises(self):
        from nextsms.exceptions import NextSMSValidationError
        with pytest.raises(NextSMSValidationError):
            self._make(api_token="tok", api_version="v1")

    def test_mobile_channel_needs_v2(self):
        from nextsms.exceptions import NextSMSValidationError
        c, _ = self._make(username="u", password="p")
        with pytest.raises(NextSMSValidationError, match="v2"):
            c._send_path("single", "mobile")

    def test_unknown_channel_raises(self):
        from nextsms.exceptions import NextSMSValidationError
        c, _ = self._make(api_token="t")
        with pytest.raises(NextSMSValidationError):
            c._send_path("single", "fax")


class TestRealHTTPAuth:
    """PooledHTTPClient builds the right auth on a real requests.Session."""

    def test_bearer_header(self):
        from nextsms.utils.http_client import PooledHTTPClient
        import requests
        h = PooledHTTPClient(api_token="abc")
        prepared = h.session.prepare_request(requests.Request("GET", "https://example.invalid/x"))
        assert prepared.headers["Authorization"] == "Bearer abc"
        assert "abc" not in repr(h.session.auth)

    def test_basic_auth(self):
        from nextsms.utils.http_client import PooledHTTPClient
        h = PooledHTTPClient(username="u", password="p")
        assert h.session.auth == ("u", "p")
        assert "Authorization" not in h.session.headers

    def test_neither_raises(self):
        from nextsms.utils.http_client import PooledHTTPClient
        with pytest.raises(ValueError):
            PooledHTTPClient()


class TestHandleResponseExtras:
    def setup_method(self):
        with patch(PATCH_TARGET) as cls:
            cls.return_value = Mock()
            self.client = NextSMS(api_token="t")

    def test_html_429_gives_short_message(self):
        resp = _make_response(429, text="<html><head><title>429 Too Many Requests</title></head></html>")
        resp.reason = "Too Many Requests"
        with pytest.raises(NextSMSRateLimitError) as ei:
            self.client._handle_response(resp)
        assert str(ei.value) == "HTTP 429 Too Many Requests"

    def test_422_is_api_error_with_errors(self):
        body = {"message": "The from field is required.", "errors": {"from": ["The from field is required."]}}
        with pytest.raises(NextSMSAPIError) as ei:
            self.client._handle_response(_make_response(422, body))
        assert ei.value.code == "VALIDATION_ERROR"
        assert ei.value.response_data["errors"]["from"]

    def test_message_ids_are_exact_strings(self):
        resp = self.client._handle_response(_make_response(200, {"messages": [
            {"to": "255712345678", "messageId": 7391827364512378881, "status": {"id": 51}},
            {"to": "25571234", "status": {"id": 69, "groupName": "REJECTED"}},
        ]}))
        assert resp.message_ids == ["7391827364512378881"]
