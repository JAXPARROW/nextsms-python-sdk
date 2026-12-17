"""
Tests for SMS functionality (API v1 paths): send_sms, send_bulk_sms,
get_message_status, get_logs, get_balance, validate_number.
"""

import pytest
from unittest.mock import Mock, patch

from nextsms import NextSMS, NextSMSResponse
from nextsms.exceptions import NextSMSValidationError

PATCH_TARGET = "nextsms.client.PooledHTTPClient"


def _make_client():
    """Return a NextSMS client whose HTTP layer is fully mocked."""
    with patch(PATCH_TARGET) as cls:
        http_mock = Mock()
        cls.return_value = http_mock
        client = NextSMS(username="u", password="p")

    # client.http is now the Mock instance created inside the patch
    # Overwrite _handle_response so it always returns a success response
    client._handle_response = Mock(
        return_value=NextSMSResponse(success=True, status_code=200, message="OK", data={})
    )
    return client


class TestSendSMS:
    def setup_method(self):
        self.client = _make_client()

    def test_valid_call_hits_endpoint(self):
        self.client.send_sms(
            sender_id="NANOTECH",
            recipient="255712345678",
            message="Hello",
        )
        self.client.http.request.assert_called_once_with(
            "POST", "api/sms/v1/text/single", json={
                "from": "NANOTECH",
                "to": "255712345678",
                "text": "Hello",
            }
        )

    def test_callback_url_warns_and_is_not_sent(self):
        # NextSMS has no per-request callback field; it is set in the dashboard.
        with pytest.warns(DeprecationWarning, match="dashboard"):
            self.client.send_sms(
                sender_id="NANOTECH",
                recipient="255712345678",
                message="Hello",
                callback_url="https://example.com/dlr",
            )
        _, kwargs = self.client.http.request.call_args
        assert "notifyUrl" not in kwargs["json"]

    def test_schedule_time_utc_becomes_eat_date_and_time(self):
        self.client.send_sms(
            sender_id="NANOTECH",
            recipient="255712345678",
            message="Scheduled",
            schedule_time="2024-05-01T22:30:00Z",
        )
        _, kwargs = self.client.http.request.call_args
        assert kwargs["json"]["date"] == "2024-05-02"
        assert kwargs["json"]["time"] == "01:30"
        assert "sendAt" not in kwargs["json"]

    def test_naive_schedule_time_is_eat(self):
        from datetime import datetime
        self.client.send_sms(
            sender_id="NANOTECH", recipient="255712345678", message="x",
            schedule_time=datetime(2026, 12, 24, 9, 5),
        )
        _, kwargs = self.client.http.request.call_args
        assert (kwargs["json"]["date"], kwargs["json"]["time"]) == ("2026-12-24", "09:05")

    def test_bad_schedule_time_raises(self):
        with pytest.raises(NextSMSValidationError, match="ISO"):
            self.client.send_sms(sender_id="NANOTECH", recipient="255712345678",
                                 message="x", schedule_time="tomorrow")

    def test_reference_and_flash_included(self):
        self.client.send_sms(sender_id="NANOTECH", recipient="255712345678",
                             message="x", reference="tx-55817", flash=True)
        _, kwargs = self.client.http.request.call_args
        assert kwargs["json"]["reference"] == "tx-55817"
        assert kwargs["json"]["flash"] == 1

    def test_reference_with_space_raises(self):
        with pytest.raises(NextSMSValidationError, match="reference"):
            self.client.send_sms(sender_id="NANOTECH", recipient="255712345678",
                                 message="x", reference="tx 1")

    def test_reference_too_long_raises(self):
        with pytest.raises(NextSMSValidationError, match="reference"):
            self.client.send_sms(sender_id="NANOTECH", recipient="255712345678",
                                 message="x", reference="r" * 51)

    def test_test_flag_uses_test_path(self):
        self.client.send_sms(sender_id="NANOTECH", recipient="255712345678",
                             message="x", test=True)
        args, _ = self.client.http.request.call_args
        assert args == ("POST", "api/sms/v1/test/text/single")

    def test_local_format_phone_accepted(self):
        self.client.send_sms(
            sender_id="NANOTECH",
            recipient="0712345678",
            message="Hello",
        )
        _, kwargs = self.client.http.request.call_args
        assert kwargs["json"]["to"] == "255712345678"

    def test_empty_message_raises(self):
        with pytest.raises(NextSMSValidationError, match="empty"):
            self.client.send_sms(
                sender_id="NANOTECH",
                recipient="255712345678",
                message="",
            )

    def test_message_too_long_raises(self):
        # 15 GSM parts x 153 = 2295 characters is the most NextSMS accepts.
        with pytest.raises(NextSMSValidationError, match="too long"):
            self.client.send_sms(
                sender_id="NANOTECH",
                recipient="255712345678",
                message="x" * 2296,
            )

    def test_fifteen_gsm_parts_accepted(self):
        self.client.send_sms(sender_id="NANOTECH", recipient="255712345678",
                             message="x" * 2295)
        self.client.http.request.assert_called_once()

    def test_unicode_limit_is_ten_parts(self):
        with pytest.raises(NextSMSValidationError, match="UNICODE"):
            self.client.send_sms(sender_id="NANOTECH", recipient="255712345678",
                                 message="\u2019" * 671)

    def test_empty_sender_id_raises(self):
        with pytest.raises(NextSMSValidationError):
            self.client.send_sms(
                sender_id="",
                recipient="255712345678",
                message="Hello",
            )

    def test_sender_id_too_long_raises(self):
        with pytest.raises(NextSMSValidationError, match="11"):
            self.client.send_sms(
                sender_id="TOOLONGSENDER",
                recipient="255712345678",
                message="Hello",
            )

    def test_invalid_phone_raises(self):
        with pytest.raises(NextSMSValidationError):
            self.client.send_sms(
                sender_id="NANOTECH",
                recipient="123",
                message="Hello",
            )

    def test_non_alphanumeric_sender_raises(self):
        with pytest.raises(NextSMSValidationError, match="alphanumeric"):
            self.client.send_sms(
                sender_id="NANO!",
                recipient="255712345678",
                message="Hello",
            )


class TestSendBulkSMS:
    def setup_method(self):
        self.client = _make_client()

    def test_valid_bulk_call(self):
        self.client.send_bulk_sms(
            sender_id="NANOTECH",
            recipients=["255712345678", "255712345679"],
            message="Bulk hello",
        )
        # Same text to many numbers = the single endpoint with a list in "to".
        self.client.http.request.assert_called_once_with(
            "POST", "api/sms/v1/text/single", json={
                "from": "NANOTECH",
                "to": ["255712345678", "255712345679"],
                "text": "Bulk hello",
            }
        )

    def test_empty_recipients_raises(self):
        with pytest.raises(NextSMSValidationError, match="one recipient"):
            self.client.send_bulk_sms(
                sender_id="NANOTECH",
                recipients=[],
                message="Hello",
            )

    def test_too_many_recipients_raises(self):
        with pytest.raises(NextSMSValidationError, match="1000"):
            self.client.send_bulk_sms(
                sender_id="NANOTECH",
                recipients=[f"2557123456{i:02d}" for i in range(1001)],
                message="Hello",
            )

    def test_invalid_recipient_in_list_raises(self):
        with pytest.raises(NextSMSValidationError):
            self.client.send_bulk_sms(
                sender_id="NANOTECH",
                recipients=["255712345678", "bad-number"],
                message="Hello",
            )


class TestGetMessageStatus:
    def setup_method(self):
        self.client = _make_client()

    def test_calls_logs_endpoint_without_filters(self):
        self.client.get_message_status("msg_123")
        self.client.http.request.assert_called_once_with(
            "GET", "api/sms/v1/logs", params={"limit": 200}
        )

    def test_reference_narrows_the_lookup(self):
        self.client.get_message_status("msg_123", reference="tx-1")
        self.client.http.request.assert_called_once_with(
            "GET", "api/sms/v1/logs", params={"limit": 200, "reference": "tx-1"}
        )

    def test_calls_logs_endpoint_with_filters(self):
        self.client.get_message_status(
            "msg_123", to="255712345678", sent_since="2020-02-01", sent_until="2020-02-20", limit=5
        )
        self.client.http.request.assert_called_once_with(
            "GET", "api/sms/v1/logs",
            params={"limit": 5, "to": "255712345678", "sentSince": "2020-02-01", "sentUntil": "2020-02-20"},
        )

    def test_empty_message_id_raises(self):
        with pytest.raises(NextSMSValidationError, match="empty"):
            self.client.get_message_status("")

    def test_filters_results_to_matching_message_id(self):
        self.client._handle_response = Mock(
            return_value=NextSMSResponse(
                success=True, status_code=200, message="OK",
                data={"results": [
                    {"messageId": "other", "status": {"groupName": "DELIVERED"}},
                    {"messageId": "msg_123", "status": {"groupName": "PENDING"}},
                ]},
            )
        )
        result = self.client.get_message_status("msg_123")
        assert result.data["results"] == [{"messageId": "msg_123", "status": {"groupName": "PENDING"}}]

    def test_no_match_returns_empty_results(self):
        self.client._handle_response = Mock(
            return_value=NextSMSResponse(
                success=True, status_code=200, message="OK",
                data={"results": [{"messageId": "other", "status": {"groupName": "DELIVERED"}}]},
            )
        )
        result = self.client.get_message_status("msg_123")
        assert result.data["results"] == []


class TestGetLogs:
    def setup_method(self):
        self.client = _make_client()

    def test_calls_logs_endpoint_without_filters(self):
        self.client.get_logs()
        self.client.http.request.assert_called_once_with(
            "GET", "api/sms/v1/logs", params={"limit": 200}
        )

    def test_limit_above_api_max_is_capped(self):
        # 0.2.0 callers passed limit=500; the API never returns more than 200.
        self.client.get_logs(limit=500)
        self.client.http.request.assert_called_once_with(
            "GET", "api/sms/v1/logs", params={"limit": 200}
        )

    def test_all_filters(self):
        from datetime import date
        self.client.get_logs(sent_since=date(2026, 12, 1), offset=200, sender="NanoBill",
                             reference="tx-1", channel="sms")
        self.client.http.request.assert_called_once_with(
            "GET", "api/sms/v1/logs", params={
                "limit": 200, "sentSince": "2026-12-01", "offset": 200,
                "from": "NanoBill", "reference": "tx-1", "channel": "sms",
            }
        )

    def test_calls_logs_endpoint_with_filters(self):
        self.client.get_logs(
            to="255712345678", sent_since="2020-02-01", sent_until="2020-02-20", limit=50
        )
        self.client.http.request.assert_called_once_with(
            "GET", "api/sms/v1/logs",
            params={"limit": 50, "to": "255712345678", "sentSince": "2020-02-01", "sentUntil": "2020-02-20"},
        )

    def test_returns_results_unfiltered(self):
        self.client._handle_response = Mock(
            return_value=NextSMSResponse(
                success=True, status_code=200, message="OK",
                data={"results": [
                    {"messageId": "a", "status": {"groupName": "DELIVERED"}},
                    {"messageId": "b", "status": {"groupName": "SENT"}},
                ]},
            )
        )
        result = self.client.get_logs()
        assert len(result.data["results"]) == 2


class TestGetBalance:
    def setup_method(self):
        self.client = _make_client()

    def test_calls_balance_endpoint(self):
        self.client.get_balance()
        self.client.http.request.assert_called_once_with("GET", "api/sms/v1/balance")


class TestValidateNumber:
    def setup_method(self):
        self.client = _make_client()

    # NextSMS has no validation endpoint: validate_number is local-only now.
    def test_validates_locally_without_api_call(self):
        with pytest.warns(DeprecationWarning):
            resp = self.client.validate_number("0712345678")
        assert resp.data["phone_number"] == "255712345678"
        assert resp.data["valid"] is True
        self.client.http.request.assert_not_called()

    def test_invalid_phone_raises_before_api_call(self):
        with pytest.warns(DeprecationWarning), pytest.raises(NextSMSValidationError):
            self.client.validate_number("not-a-number")
        self.client.http.request.assert_not_called()
