"""
Tests for 0.3.0 additions: API v2 paths, out-of-credit detection, send_multi,
delivery reports, sms_count, status outcomes, webhooks and part counting.

Response bodies are copied from live NextSMS responses (2026-12-17) or from
the official v2 docs.
"""

import json
from unittest.mock import Mock, patch

import pytest
from requests import Response

from nextsms import NextSMS, statuses
from nextsms.exceptions import (
    NextSMSInsufficientBalanceError,
    NextSMSValidationError,
    NextSMSWebhookError,
)
from nextsms.utils.encoding import count_parts
from nextsms.webhooks import DeliveryCallback, ReplyCallback, parse_callback

PATCH_TARGET = "nextsms.client.PooledHTTPClient"


def _response(status_code, body):
    resp = Mock(spec=Response)
    resp.status_code = status_code
    resp.reason = "OK"
    resp.text = json.dumps(body)
    resp.json.return_value = body
    return resp


def _client(body=None, **kw):
    """Client with the HTTP layer mocked; _handle_response stays real."""
    kw = kw or {"api_token": "tok"}
    with patch(PATCH_TARGET) as cls:
        cls.return_value = Mock()
        c = NextSMS(**kw)
    c.http.request.return_value = _response(200, body if body is not None else {"messages": []})
    return c


LIVE_SEND = {"messages": [{
    "to": "255755660639",
    "status": {"groupId": 18, "groupName": "PENDING", "id": 51, "name": "ENROUTE (SENT)",
               "description": "Message sent to next instance"},
    "messageId": 391959657196823182,
    "message": "NanoBill test: NextSMS API v2 token send. Please ignore.",
    "smsCount": 1, "price": 15,
}]}


def _no_credit(to):
    return {"to": to, "status": {"groupId": 19, "groupName": "REJECTED", "id": 57,
                                 "name": "FAILED_NOT_ENOUGH_CREDITS",
                                 "description": "Not enough credits"}, "smsCount": 0}


class TestV2Send:
    def test_single_send_v2_path_and_ids(self):
        c = _client(LIVE_SEND)
        resp = c.send_sms("NanoBill", "0755660639", "hi", reference="nb-1")
        args, kwargs = c.http.request.call_args
        assert args == ("POST", "api/sms/v2/text/single")
        assert kwargs["json"] == {"from": "NanoBill", "to": "255755660639", "text": "hi",
                                  "reference": "nb-1"}
        assert resp.message_ids == ["391959657196823182"]

    def test_mobile_channel_does_not_need_sender(self):
        c = _client(LIVE_SEND)
        c.send_sms("", "255755660639", "hi", channel="mobile")
        args, kwargs = c.http.request.call_args
        assert args == ("POST", "api/mobile/v2/text/single")
        assert "from" not in kwargs["json"]

    def test_whatsapp_send_sms_refused(self):
        c = _client()
        with pytest.raises(NextSMSValidationError, match="template"):
            c.send_sms("NanoBill", "255755660639", "hi", channel="whatsapp")
        c.http.request.assert_not_called()

    def test_test_mode_client(self):
        c = _client(LIVE_SEND, api_token="t", test_mode=True)
        c.send_sms("NanoBill", "255755660639", "hi")
        assert c.http.request.call_args[0][1] == "api/sms/v2/test/text/single"


class TestOutOfCredit:
    def test_single_recipient_no_credit_raises(self):
        c = _client({"messages": [_no_credit("255712345678")]})
        with pytest.raises(NextSMSInsufficientBalanceError) as ei:
            c.send_sms("NanoBill", "255712345678", "hi")
        assert ei.value.code == "FAILED_NOT_ENOUGH_CREDITS"

    def test_prepaid_package_expired_counts_as_no_credit(self):
        body = {"messages": [{"to": "255712345678", "status": {
            "groupId": 19, "groupName": "REJECTED", "id": 60,
            "name": "REJECTED_PREPAID_PACKAGE_EXPIRED"}}]}
        with pytest.raises(NextSMSInsufficientBalanceError):
            _client(body).send_sms("NanoBill", "255712345678", "hi")

    def test_partial_send_does_not_raise(self):
        body = {"messages": [LIVE_SEND["messages"][0], _no_credit("255712345678")]}
        resp = _client(body).send_bulk_sms("NanoBill", ["255755660639", "255712345678"], "hi")
        assert resp.message_ids == ["391959657196823182"]

    def test_other_rejection_does_not_raise(self):
        body = {"messages": [{"to": "255712345678", "status": {
            "groupId": 19, "groupName": "REJECTED", "id": 56, "name": "REJECTED_SOURCE"}}]}
        resp = _client(body).send_sms("NanoBill", "255712345678", "hi")
        assert resp.success and resp.message_ids == []


class TestSendMulti:
    def test_body_shape(self):
        c = _client(LIVE_SEND)
        c.send_multi(
            [{"to": "0712345678", "text": "Hi Asha"},
             {"from": "OTHER", "to": ["255754000111"], "text": "Hi John"}],
            sender_id="NanoBill", reference="batch-77",
        )
        args, kwargs = c.http.request.call_args
        assert args == ("POST", "api/sms/v2/text/multi")
        assert kwargs["json"] == {"messages": [
            {"from": "NanoBill", "to": "255712345678", "text": "Hi Asha"},
            {"from": "OTHER", "to": ["255754000111"], "text": "Hi John"},
        ], "reference": "batch-77"}

    def test_limits_and_validation(self):
        c = _client()
        with pytest.raises(NextSMSValidationError, match="500"):
            c.send_multi([{"to": "255712345678", "text": "x"}] * 501, sender_id="NanoBill")
        with pytest.raises(NextSMSValidationError, match="sender_id"):
            c.send_multi([{"to": "255712345678", "text": "x"}])
        with pytest.raises(NextSMSValidationError, match="empty"):
            c.send_multi([{"to": "255712345678", "text": ""}], sender_id="NanoBill")
        with pytest.raises(NextSMSValidationError, match="WhatsApp"):
            c.send_multi([{"to": "255712345678", "text": "x"}], channel="whatsapp")
        c.http.request.assert_not_called()


class TestReadsV2:
    def test_delivery_report_by_message_id(self):
        c = _client({"results": []})
        c.get_delivery_report(391959657196823182)
        c.http.request.assert_called_once_with(
            "GET", "api/v2/reports", params={"messageId": "391959657196823182"})

    def test_collect_delivery_reports_inbox(self):
        c = _client({"results": []})
        c.collect_delivery_reports(size=1000, sender="NanoBill")
        c.http.request.assert_called_once_with(
            "GET", "api/v2/reports", params={"size": 200, "sender": "NanoBill"})

    def test_logs_with_text(self):
        c = _client({"results": []})
        c.get_logs_with_text(reference="nb-1")
        c.http.request.assert_called_once_with(
            "GET", "api/v2/msglogs", params={"limit": 15, "reference": "nb-1"})
        with pytest.raises(NextSMSValidationError):
            c.get_logs_with_text(limit=16)

    def test_get_message_status_matches_live_log_entry(self):
        live_log = {"results": [{
            "messageId": "391959657196823182", "reference": "nb-v2-test-1217",
            "sentAt": "2026-12-17 17:27:00", "doneAt": "2026-12-17 17:27:47",
            "to": "255755660639", "channel": "Internet SMS", "from": "NanoBill", "smsCount": 1,
            "status": {"groupId": 20, "groupName": "DELIVERED", "id": 73, "name": "DELIVERED"},
            "delivery": "DELIVERED"}]}
        c = _client(live_log)
        r = c.get_message_status(391959657196823182, reference="nb-v2-test-1217")
        assert statuses.status_outcome(r.data["results"][0]["status"]) == statuses.DELIVERED

    def test_balance_v2(self):
        c = _client({"sms_balance": 70890, "display": "70,890 TZS"})
        assert c.get_balance().data["sms_balance"] == 70890
        c.http.request.assert_called_once_with("GET", "api/v2/balance")

    def test_sms_count_v2(self):
        c = _client({"smsCount": 1, "charUsed": 11, "charRemaining": 149,
                     "charPerSms": 160, "encoding": "GSM"})
        assert c.sms_count("Hello World").data["smsCount"] == 1
        c.http.request.assert_called_once_with(
            "POST", "api/sms/v2/sms_count", json={"text": "Hello World"})

    def test_sms_count_needs_v2(self):
        c = _client(username="u", password="p")
        with pytest.raises(NextSMSValidationError, match="v2"):
            c.sms_count("x")


class TestStatuses:
    @pytest.mark.parametrize("sid,expected", [
        (73, "delivered"), (108, "delivered"),
        (76, "failed"), (74, "failed"), (75, "failed"), (80, "failed"), (112, "failed"),
        (57, "failed"), (69, "failed"), (120, "failed"),
        (51, "pending"), (52, "pending"), (77, "pending"), (88, "pending"), (109, "pending"),
        (78, "unknown"),
    ])
    def test_outcome_by_id(self, sid, expected):
        assert statuses.outcome(sid) == expected
        assert statuses.outcome(str(sid)) == expected  # callbacks send "73"

    def test_fallbacks(self):
        assert statuses.outcome(None, "DELIVERED") == "delivered"
        assert statuses.outcome(None, "REJECTED_SOMETHING_NEW") == "failed"
        assert statuses.outcome(999, None, "REJECTED") == "failed"
        assert statuses.outcome(999, "NEW_THING") == "pending"
        assert statuses.status_outcome(None) == "pending"

    def test_live_report_group_name(self):
        # Live logs file DELIVERED under groupName "DELIVERED" (docs say DELIVERY).
        assert statuses.status_outcome(
            {"groupId": 20, "groupName": "DELIVERED", "id": 73, "name": "DELIVERED"}) == "delivered"


class TestWebhooks:
    TOKEN = "s3cret-verify"

    def test_delivery_callback(self):
        body = json.dumps({"token": self.TOKEN, "messageId": "7391827364512378881",
                           "status": "DELIVERED", "id": "73"}).encode()
        cb = parse_callback(body, self.TOKEN)
        assert isinstance(cb, DeliveryCallback)
        assert (cb.message_id, cb.status, cb.status_id, cb.outcome) == \
            ("7391827364512378881", "DELIVERED", 73, "delivered")
        assert cb.is_final

    def test_numeric_message_id_stays_exact(self):
        body = b'{"token": "s3cret-verify", "messageId": 7391827364512378881, "status": "UNDELIVERABLE", "id": 76}'
        cb = parse_callback(body, self.TOKEN)
        assert cb.message_id == "7391827364512378881"
        assert cb.outcome == "failed"

    def test_reply_callback(self):
        cb = parse_callback({"token": self.TOKEN, "messageId": "1", "response": "Yes",
                             "payload": "confirm-1001", "text": "Yes"}, self.TOKEN)
        assert isinstance(cb, ReplyCallback)
        assert cb.payload == "confirm-1001"

    @pytest.mark.parametrize("body", [
        b'{"token": "wrong", "messageId": "1", "status": "DELIVERED", "id": "73"}',
        b'{"messageId": "1", "status": "DELIVERED", "id": "73"}',
        b'{"token": "s3cret-verify", "status": "DELIVERED", "id": "73"}',
        b'{"token": "s3cret-verify", "messageId": "1"}',
        b'not json',
        b'[1, 2]',
    ])
    def test_rejected(self, body):
        with pytest.raises(NextSMSWebhookError):
            parse_callback(body, self.TOKEN)

    def test_empty_verify_token_is_a_config_error(self):
        with pytest.raises(ValueError):
            parse_callback({"token": "", "messageId": "1", "status": "DELIVERED"}, "")


class TestPartCount:
    @pytest.mark.parametrize("text,parts,enc", [
        ("", 0, "GSM"),
        ("Hello World", 1, "GSM"),
        ("x" * 160, 1, "GSM"),
        ("x" * 161, 2, "GSM"),
        ("x" * 306, 2, "GSM"),
        ("x" * 307, 3, "GSM"),
        ("{" * 80, 1, "GSM"),  # extension chars count 2
        ("{" * 81, 2, "GSM"),
        ("’" * 70, 1, "UNICODE"),
        ("’" * 71, 2, "UNICODE"),
        ("Habari \U0001F600", 1, "UNICODE"),
    ])
    def test_counts(self, text, parts, enc):
        c = count_parts(text)
        assert (c.parts, c.encoding) == (parts, enc)

    def test_live_voucher_text_matches_api(self):
        # NextSMS sms_count said: 1 part, 110 chars, GSM.
        text = ("Vocha yako: 4RU1E62F416K. Kifurushi: masaa_24 (TZS 1500), Data: Unlimited, "
                "Muda: 1.0 days. Msaada: 0767673938.")
        assert count_parts(text) == (1, 110, "GSM")
