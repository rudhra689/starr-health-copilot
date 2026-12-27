"""Tests for SOAP 1.1 client: session expiry renewal, retry backoff, and RequestId idempotency (M6)."""

import sys
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.soap_client import StarrSoapClient


def _xml_response(body: str, status_code: int = 200) -> httpx.Response:
    env = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
        'xmlns:core="http://starrhealth.example/core/v1">'
        f"<soapenv:Body>{body}</soapenv:Body>"
        "</soapenv:Envelope>"
    )
    return httpx.Response(status_code=status_code, text=env)


def test_soap_session_expiry_auto_relogin():
    client = StarrSoapClient(
        endpoint="http://mock-soap.local/core",
        username="sandbox",
        password="secret",
        max_retries=2,
    )
    calls = []

    def fake_post(self_http, url, content, headers):
        action = headers["SOAPAction"].split("/")[-1].strip('"')
        calls.append((action, content.decode()))
        if action == "Login":
            token = "TOK_1" if len([c for c in calls if c[0] == "Login"]) == 1 else "TOK_2"
            return _xml_response(f"<core:LoginResponse><core:SessionToken>{token}</core:SessionToken></core:LoginResponse>")
        if action == "GetPolicy":
            if "TOK_1" in content.decode():
                return _xml_response(
                    "<soapenv:Fault><faultcode>SESSION_EXPIRED</faultcode><faultstring>SESSION_EXPIRED</faultstring></soapenv:Fault>",
                    status_code=500,
                )
            return _xml_response(
                "<core:GetPolicyResponse><core:Policy>"
                "<core:PolicyNumber>STH2400074</core:PolicyNumber>"
                "<core:Plan>SMART</core:Plan>"
                "<core:MemberName>Geeta Menon</core:MemberName>"
                "<core:Age>52</core:Age>"
                "<core:SumInsured>500000</core:SumInsured>"
                "<core:FirstPolicyStartDate>2024-01-20</core:FirstPolicyStartDate>"
                "</core:Policy></core:GetPolicyResponse>"
            )
        raise AssertionError(f"Unexpected action {action}")

    with patch.object(httpx.Client, "post", fake_post):
        pol = client.get_policy("STH2400074", use_cache=False)

    assert pol["Plan"] == "SMART"
    assert pol["SumInsured"] == 500000.0
    assert len([c for c in calls if c[0] == "Login"]) == 2


def test_soap_submit_retry_and_idempotency():
    client = StarrSoapClient(
        endpoint="http://mock-soap.local/core",
        username="sandbox",
        password="secret",
        max_retries=2,
    )
    seen_request_ids = []
    attempts = {"submit": 0}

    def fake_post(self_http, url, content, headers):
        action = headers["SOAPAction"].split("/")[-1].strip('"')
        body = content.decode()
        if action == "Login":
            return _xml_response("<core:LoginResponse><core:SessionToken>TOK_OK</core:SessionToken></core:LoginResponse>")
        if action == "SubmitClaimDecision":
            attempts["submit"] += 1
            # Extract RequestId
            start = body.index("<ns:RequestId>") + len("<ns:RequestId>")
            end = body.index("</ns:RequestId>")
            seen_request_ids.append(body[start:end])
            if attempts["submit"] == 1:
                return _xml_response(
                    "<soapenv:Fault><faultcode>SYSTEM_BUSY</faultcode><faultstring>SYSTEM_BUSY</faultstring></soapenv:Fault>",
                    status_code=503,
                )
            return _xml_response(
                "<core:SubmitClaimDecisionResponse>"
                "<core:ReferenceNumber>REF-999111</core:ReferenceNumber>"
                "<core:Status>SUBMITTED</core:Status>"
                "</core:SubmitClaimDecisionResponse>"
            )
        raise AssertionError(f"Unexpected action {action}")

    with patch.object(httpx.Client, "post", fake_post), patch("time.sleep", return_value=None):
        res = client.submit_claim_decision(
            claim_id="CLM001",
            decision="approve",
            payable_amount=51300,
            remarks="OK",
            request_id="REQ-IDEMP-001",
        )

    assert res["ReferenceNumber"] == "REF-999111"
    assert attempts["submit"] == 2
    assert seen_request_ids == ["REQ-IDEMP-001", "REQ-IDEMP-001"]


def test_soap_timeout_reconciles_remote_status():
    client = StarrSoapClient(
        endpoint="http://mock-soap.local/core",
        username="sandbox",
        password="secret",
        max_retries=1,
    )

    def fake_post(self_http, url, content, headers):
        action = headers["SOAPAction"].split("/")[-1].strip('"')
        if action == "Login":
            return _xml_response("<core:LoginResponse><core:SessionToken>TOK_OK</core:SessionToken></core:LoginResponse>")
        if action == "SubmitClaimDecision":
            raise httpx.TimeoutException("read timeout")
        if action == "GetClaimStatus":
            return _xml_response(
                "<core:GetClaimStatusResponse>"
                "<core:Status>SUBMITTED</core:Status>"
                "<core:ReferenceNumber>REF-RECONCILED</core:ReferenceNumber>"
                "<core:PayableAmount>50000</core:PayableAmount>"
                "</core:GetClaimStatusResponse>"
            )
        raise AssertionError(action)

    with patch.object(httpx.Client, "post", fake_post):
        res = client.submit_claim_decision(
            claim_id="CLM002", decision="partial", payable_amount=50000, remarks="test", request_id="REQ-REC"
        )
    assert res["ReferenceNumber"] == "REF-RECONCILED"
    assert res.get("reconciled") is True
