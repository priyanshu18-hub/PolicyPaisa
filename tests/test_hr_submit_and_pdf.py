"""Tests for HR claim submission outbox recording and company PDF policy parsing."""
import asyncio
import io
import json
from unittest.mock import patch

from fastapi import UploadFile
from fastapi.testclient import TestClient
import pytest

from policypaisa import config, hr_store, policy_pdf
import server


def _make_sample_pdf_bytes() -> bytes:
    """Create a tiny valid 1-page PDF containing company reimbursement text."""
    text_stream = (
        "BT /F1 12 Tf 50 750 Td "
        "(Company: Acme Corp) Tj 0 -20 Td "
        "(Daily meal limit: Grade A Rs. 1500, Grade B Rs. 1100, Grade C Rs. 800.) Tj 0 -20 Td "
        "(Cab per trip Metro: Grade A Rs. 2000, Grade B Rs. 1400, Grade C Rs. 900.) Tj 0 -20 Td "
        "(Cab per trip Non-metro: Grade A Rs. 1200, Grade B Rs. 900, Grade C Rs. 600.) Tj 0 -20 Td "
        "(Hotel per night Metro: Grade A Rs. 8000, Grade B Rs. 5500, Grade C Rs. 3500.) Tj 0 -20 Td "
        "(Mobile and internet per month: Grade A Rs. 2500, Grade B Rs. 1800, Grade C Rs. 1000.) Tj 0 -20 Td "
        "(Department head approval above Rs. 15000. Receipt required above Rs. 500.) Tj 0 -20 Td "
        "(Submit a claim within 45 days. Payout within 7 working days. Air tickets booked at least 14 days in advance.) Tj "
        "ET"
    ).encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(text_stream)} >>\nstream\n".encode("ascii") + text_stream + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return buf.getvalue()


def test_submit_claim_succeeds_without_nameerror(tmp_path):
    store_file = tmp_path / "hr_portal.json"
    calls = []

    def fake_send(recips, subject, body):
        calls.append((recips, subject, body))
        return {
            "ts": "2026-12-14 01:00", "to": list(recips),
            "subject": subject, "body": body, "status": "sent", "reason": "ok", "mailto": ""
        }

    with patch.object(hr_store, "_PATH", store_file), \
         patch.object(hr_store.notifier, "send_email", side_effect=fake_send):
        rec = hr_store.submit_claim("Test Emp", "B", "metro", "Meal claim", 650, 650, 0, "Lunch", employee_email="emp@example.com")
        assert rec["id"].startswith("CLM-")
        saved = json.loads(store_file.read_text(encoding="utf-8"))
        assert saved["claims"][0]["id"] == rec["id"]
        assert len(saved["outbox"]) == 2
        assert any("emp@example.com" in c[0] and "under review" in c[2].lower() for c in calls)
        assert any("d0378369@gmail.com" in c[0] for c in calls)


def test_parse_policy_pdf_extracts_company_limits():
    pdf_bytes = _make_sample_pdf_bytes()
    with patch.object(config, "LLM_PROVIDER", "mock"):
        res = policy_pdf.parse_policy_pdf(pdf_bytes, filename="acme_policy.pdf")
    p = res["patch"]
    assert res["pages"] == 1
    assert p["company_name"] == "Acme Corp"
    assert p["meals_per_day"] == {"A": 1500, "B": 1100, "C": 800}
    assert p["cab_per_trip"]["metro"] == {"A": 2000, "B": 1400, "C": 900}
    assert p["cab_per_trip"]["non-metro"] == {"A": 1200, "B": 900, "C": 600}
    assert p["hotel_per_night"]["metro"] == {"A": 8000, "B": 5500, "C": 3500}
    assert p["mobile_per_month"] == {"A": 2500, "B": 1800, "C": 1000}
    assert p["dept_head_above"] == 15000
    assert p["receipt_above"] == 500
    assert p["submit_within_days"] == 45
    assert p["payout_working_days"] == 7
    assert p["air_advance_days"] == 14


def test_api_upload_policy_pdf_endpoint(tmp_path):
    store_file = tmp_path / "hr_portal.json"
    pdf_bytes = _make_sample_pdf_bytes()
    up = UploadFile(filename="acme_policy.pdf", file=io.BytesIO(pdf_bytes))
    with patch.object(hr_store, "_PATH", store_file), \
         patch.object(config, "LLM_PROVIDER", "mock"), \
         patch.object(hr_store.notifier, "send_email", return_value={
             "ts": "2026-12-14 01:00", "to": ["d0378369@gmail.com"],
             "subject": "test", "body": "body", "status": "sent", "reason": "ok", "mailto": ""
         }):
        body = asyncio.run(server.api_hr_upload_policy_pdf(file=up, publish=True, _user="hr"))
        assert body["ok"] is True
        assert body["published"] is True
        assert body["draft"]["meals_per_day"]["A"] == 1500
        assert body["draft"]["company_name"] == "Acme Corp"
        # Restore v2 so global state stays clean
        hr_store.reset_policy_v3(notify=False)


def test_submit_claim_with_receipts_and_validation(tmp_path):
    store_file = tmp_path / "hr_portal.json"
    pdf_bytes = _make_sample_pdf_bytes()
    with patch.object(hr_store, "_PATH", store_file), \
         patch.object(hr_store.notifier, "send_email", return_value={
             "ts": "2026-12-14 01:00", "to": ["emp@example.com"],
             "subject": "s", "body": "b", "status": "not_sent", "reason": "ok", "mailto": "",
         }) as mock_send:
        rec = hr_store.submit_claim(
            "Priya Nair", "B", "metro", "Cab ₹900, Hotel ₹4,000", 4900, 4900, 0,
            employee_email="priya@example.com",
            receipts=[
                {"filename": "../uber_cab.pdf", "content": pdf_bytes, "content_type": "application/pdf", "category": "cab"},
                {"filename": "hotel.png", "content": b"\x89PNG\r\n\x1a\nfakepng", "content_type": "image/png", "category": "hotel"},
            ],
        )
        assert len(rec["receipts"]) == 2
        assert rec["receipts"][0]["filename"] == "uber_cab.pdf"
        assert rec["receipts"][0]["category"] == "cab"
        meta, path = hr_store.get_claim_receipt(rec["id"], rec["receipts"][0]["id"])
        assert meta is not None and path is not None and path.read_bytes() == pdf_bytes
        assert any("Receipts Attached: 2" in call.args[2] for call in mock_send.call_args_list)

        with pytest.raises(ValueError, match="Unsupported receipt file"):
            hr_store.submit_claim(
                "Priya", "B", "metro", "Cab ₹500", 500, 500, 0,
                receipts=[{"filename": "bad.exe", "content": b"MZ", "content_type": "application/octet-stream"}],
            )
        with pytest.raises(ValueError, match="empty"):
            hr_store.submit_claim(
                "Priya", "B", "metro", "Cab ₹500", 500, 500, 0,
                receipts=[{"filename": "empty.pdf", "content": b"", "content_type": "application/pdf"}],
            )


def test_api_submit_claim_with_receipts_and_hr_download(tmp_path):
    store_file = tmp_path / "hr_portal.json"
    pdf_bytes = _make_sample_pdf_bytes()
    client = TestClient(server.app)
    with patch.object(hr_store, "_PATH", store_file), \
         patch.object(hr_store.notifier, "send_email", return_value={
             "ts": "2026-12-14 01:00", "to": ["emp@example.com"],
             "subject": "s", "body": "b", "status": "not_sent", "reason": "ok", "mailto": "",
         }):
        # JSON submit still works without receipts and returns mail statuses
        r_json = client.post("/api/hr/claims", json={
            "employee": "Json User", "grade": "B", "city_type": "metro",
            "summary": "Meals ₹500", "claimed": 500, "eligible": 500, "excess": 0,
        })
        assert r_json.status_code == 200
        assert r_json.json()["claim"]["receipts"] == []
        assert r_json.json()["mail"]["status"] == "not_sent"
        assert r_json.json()["employee_mail"]["status"] == "not_sent"

        # Multipart submit with required receipt
        r_mp = client.post(
            "/api/hr/claims",
            data={
                "employee": "Aarav", "employee_email": "aarav@example.com",
                "grade": "A", "city_type": "metro", "version": "v2",
                "summary": "Cab ₹1,100", "claimed": "1100", "eligible": "1100", "excess": "0",
                "note": "Airport cab", "receipt_categories": json.dumps(["cab"]),
            },
            files=[("receipts", ("cab_bill.pdf", pdf_bytes, "application/pdf"))],
        )
        assert r_mp.status_code == 200
        claim = r_mp.json()["claim"]
        assert len(claim["receipts"]) == 1
        rid = claim["receipts"][0]["id"]
        cid = claim["id"]

        # Unauthenticated download blocked
        assert client.get(f"/api/hr/claims/{cid}/receipts/{rid}").status_code == 401

        # HR login + download works
        login = client.post("/api/hr/login", json={"username": config.HR_USER, "password": config.HR_PASSWORD})
        assert login.status_code == 200
        tok = login.json()["token"]
        dl = client.get(f"/api/hr/claims/{cid}/receipts/{rid}", headers={"X-HR-Token": tok})
        assert dl.status_code == 200
        assert dl.content == pdf_bytes

        # Mark needs_receipt, then upload follow-up receipt and verify status returns to pending
        dec = client.post(f"/api/hr/claims/{cid}/decision", json={"status": "needs_receipt", "hr_note": "Attach hotel"}, headers={"X-HR-Token": tok})
        assert dec.status_code == 200 and dec.json()["claim"]["status"] == "needs_receipt"
        up2 = client.post(
            f"/api/hr/claims/{cid}/receipts",
            data={"actor": "Aarav", "receipt_categories": json.dumps(["hotel"])},
            files=[("receipts", ("hotel_inv.png", b"\x89PNG\r\n\x1a\nhotel", "image/png"))],
        )
        assert up2.status_code == 200
        assert len(up2.json()["claim"]["receipts"]) == 2
        assert up2.json()["claim"]["status"] == "pending"


class _FakeHttpResp:
    def __init__(self, status=200, body='{"ok": true}'):
        self.status = status
        self._body = body.encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_notifier_https_transports(monkeypatch):
    from policypaisa import notifier

    seen = []

    def fake_urlopen(req, timeout=15):
        seen.append((req.full_url, dict(req.header_items()), json.loads(req.data.decode("utf-8"))))
        return _FakeHttpResp(200, '{"ok": true}')

    monkeypatch.setattr(notifier.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "SMTP_FROM", "hr@example.com")

    # 1. HTTPS Webhook (e.g. Google Apps Script)
    monkeypatch.setattr(config, "EMAIL_WEBHOOK_URL", "https://script.google.com/macros/s/abc/exec")
    monkeypatch.setattr(config, "EMAIL_WEBHOOK_SECRET", "topsecret")
    monkeypatch.setattr(config, "BREVO_API_KEY", "")
    monkeypatch.setattr(config, "RESEND_API_KEY", "")
    res = notifier.send_email(["emp@example.com"], "Test Subject", "Hello")
    assert res["status"] == "sent"
    assert "webhook" in res["reason"].lower()
    assert seen[-1][0] == "https://script.google.com/macros/s/abc/exec"
    assert seen[-1][2]["secret"] == "topsecret"

    # 2. Brevo HTTPS API
    monkeypatch.setattr(config, "EMAIL_WEBHOOK_URL", "")
    monkeypatch.setattr(config, "BREVO_API_KEY", "xkeysib-test")
    res = notifier.send_email(["emp@example.com"], "Brevo Subject", "Hello")
    assert res["status"] == "sent"
    assert seen[-1][0] == "https://api.brevo.com/v3/smtp/email"

    # 3. Resend HTTPS API
    monkeypatch.setattr(config, "BREVO_API_KEY", "")
    monkeypatch.setattr(config, "RESEND_API_KEY", "re_test")
    res = notifier.send_email(["emp@example.com"], "Resend Subject", "Hello")
    assert res["status"] == "sent"
    assert seen[-1][0] == "https://api.resend.com/emails"
