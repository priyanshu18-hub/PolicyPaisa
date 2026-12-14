"""Email notification helper for HR claim decisions and policy changes (SMTP with Outbox/mailto fallback)."""
import smtplib, time, urllib.parse
from email.message import EmailMessage
from . import config


def smtp_configured():
    return bool(config.SMTP_HOST.strip())


def _mailto(recipients, subject, body):
    to = ",".join(recipients)
    q = urllib.parse.urlencode({"subject": subject, "body": body[:1800]})
    return f"mailto:{urllib.parse.quote(to)}?{q}"


def send_email(recipients, subject, body):
    """Send an email via configured SMTP, or return an honest not_sent/failed status with a mailto link."""
    recips = [r.strip() for r in (recipients or []) if r and "@" in r]
    if not recips:
        return {
            "ts": time.strftime("%Y-%m-%d %H:%M"),
            "to": [],
            "subject": subject,
            "body": body,
            "status": "skipped",
            "reason": "No recipient email address provided.",
            "mailto": _mailto([], subject, body),
        }
    if not smtp_configured():
        return {
            "ts": time.strftime("%Y-%m-%d %H:%M"),
            "to": recips,
            "subject": subject,
            "body": body,
            "status": "not_sent",
            "reason": "SMTP not configured (recorded in Outbox; configure SMTP in .env or HR Settings to send directly).",
            "mailto": _mailto(recips, subject, body),
        }

    sender = config.SMTP_FROM or config.SMTP_USER or "noreply@policypaisa.local"
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(recips)
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        if int(config.SMTP_PORT) == 465:
            with smtplib.SMTP_SSL(config.SMTP_HOST, int(config.SMTP_PORT), timeout=15) as srv:
                if config.SMTP_USER and config.SMTP_PASS:
                    srv.login(config.SMTP_USER, config.SMTP_PASS)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(config.SMTP_HOST, int(config.SMTP_PORT), timeout=15) as srv:
                srv.ehlo()
                try:
                    srv.starttls()
                    srv.ehlo()
                except smtplib.SMTPException:
                    pass
                if config.SMTP_USER and config.SMTP_PASS:
                    srv.login(config.SMTP_USER, config.SMTP_PASS)
                srv.send_message(msg)
        return {
            "ts": time.strftime("%Y-%m-%d %H:%M"),
            "to": recips,
            "subject": subject,
            "body": body,
            "status": "sent",
            "reason": f"Delivered via {config.SMTP_HOST}:{config.SMTP_PORT}",
            "mailto": _mailto(recips, subject, body),
        }
    except Exception as exc:
        return {
            "ts": time.strftime("%Y-%m-%d %H:%M"),
            "to": recips,
            "subject": subject,
            "body": body,
            "status": "failed",
            "reason": str(exc)[:240],
            "mailto": _mailto(recips, subject, body),
        }


def notify_claim_decision(claim, extra_note=""):
    label = claim["status"].replace("_", " ").upper()
    subject = f"[PolicyPaisa] Claim {claim['id']} {label} (₹{claim['eligible']:,})"
    body = (
        f"Hi {claim['employee']},\n\n"
        f"Your reimbursement claim {claim['id']} has been updated to: {label}.\n"
        f"Summary: {claim['summary']}\n"
        f"Claimed: ₹{claim['claimed']:,} | Eligible: ₹{claim['eligible']:,} | Excess: ₹{claim['excess']:,}\n"
        f"Policy: {claim['version']} (Grade {claim['grade']}, {claim['city_type']})\n"
    )
    note = extra_note or claim.get("hr_note")
    if note:
        body += f"HR Note: {note}\n"
    if claim["status"] == "approved":
        body += "\nFinance processes approved payouts within policy working days (§7.4).\n"
    elif claim["status"] == "rejected":
        body += "\nIf this was rejected by mistake or you have an explanation, you can open a Mistake Reversal / Appeal PR in PolicyPaisa.\n"
    elif claim["status"] == "needs_receipt":
        body += "\nPlease upload/attach the missing receipt or invoice (§7.2).\n"
    body += "\n— PolicyPaisa HR Portal"
    return send_email([claim.get("employee_email", "")], subject, body)


def notify_policy_change(action, diffs, recipients):
    subject = f"[PolicyPaisa] Reimbursement Policy Update: {action}"
    diff_lines = "\n".join(f"- {d}" for d in (diffs or [])) or "- Policy limits updated"
    body = (
        f"Hello,\n\n"
        f"PolicyPaisa HR has published a reimbursement policy update ({action}).\n\n"
        f"Changes:\n{diff_lines}\n\n"
        f"The AI Assistant and Claim Calculator now use the updated policy.\n\n"
        f"— PolicyPaisa HR Portal"
    )
    return send_email(recipients, subject, body)


def notify_claim_submitted(claim, hr_emails=None):
    """Notify HR when an employee submits a reimbursement claim for approval."""
    recips = hr_emails or [e.strip() for e in (config.HR_NOTIFY_EMAILS or "").split(",") if e.strip()]
    subject = f"[PolicyPaisa] New Claim {claim['id']} for Approval — {claim['employee']} (₹{claim['claimed']:,})"
    body = (
        f"Hello HR Team,\n\n"
        f"A new reimbursement claim has been submitted for approval:\n\n"
        f"Claim ID: {claim['id']}\n"
        f"Employee: {claim['employee']} ({claim.get('employee_email') or 'no email provided'})\n"
        f"Grade / City: Grade {claim['grade']}, {claim['city_type']} (Policy {claim['version']})\n"
        f"Summary: {claim['summary']}\n"
        f"Claimed: ₹{claim['claimed']:,} | Eligible: ₹{claim['eligible']:,} | Excess: ₹{claim['excess']:,}\n"
        f"Dept Head Approval Needed: {'Yes' if claim.get('needs_dept_head') else 'No'}\n"
    )
    receipts = claim.get("receipts") or []
    if receipts:
        names = ", ".join(r.get("filename", "receipt") for r in receipts)
        body += f"Receipts Attached: {len(receipts)} ({names})\n"
    if claim.get("note"):
        body += f"Employee Note: {claim['note']}\n"
    body += "\nPlease review and approve/reject this claim in the PolicyPaisa HR Portal.\n\n— PolicyPaisa"
    return send_email(recips, subject, body)


def notify_claim_received_employee(claim):
    """Send an acknowledgment email from HR to the employee confirming their claim is under review."""
    subject = f"[PolicyPaisa] Claim {claim['id']} Received — Under HR Review (₹{claim['claimed']:,})"
    body = (
        f"Hi {claim['employee']},\n\n"
        f"HR has received your reimbursement claim request ({claim['id']}) and it is currently under review.\n\n"
        f"Summary: {claim['summary']}\n"
        f"Claimed: ₹{claim['claimed']:,} | Estimated Eligible: ₹{claim['eligible']:,} | Excess: ₹{claim['excess']:,}\n"
        f"Policy: {claim['version']} (Grade {claim['grade']}, {claim['city_type']})\n\n"
    )
    receipts = claim.get("receipts") or []
    if receipts:
        names = ", ".join(r.get("filename", "receipt") for r in receipts)
        body += f"Receipts Attached: {len(receipts)} ({names})\n\n"
    body += (
        f"You will receive another email once HR reviews your claim.\n\n"
        f"— PolicyPaisa HR Portal"
    )
    return send_email([claim.get("employee_email", "")], subject, body)
