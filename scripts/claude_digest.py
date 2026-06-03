#!/usr/bin/env python3
"""
Daily Claude & Anthropic email digest.
Reads Gmail, filters relevant threads, summarizes with Claude, sends digest.

Required env vars:
  GMAIL_CREDENTIALS_JSON  — Google OAuth2 credentials JSON (from Cloud Console)
  GMAIL_TOKEN_JSON        — OAuth2 token JSON (refresh_token, access_token, etc.)
  ANTHROPIC_API_KEY       — Anthropic API key
  DIGEST_EMAIL            — Recipient email (defaults to authenticated user)
"""

import os
import json
import base64
import re
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import anthropic
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

SEARCH_QUERIES = [
    "(subject:Claude OR subject:Anthropic OR from:anthropic.com) newer_than:1d",
    '("Claude" OR "Anthropic") (newsletter OR update OR release OR announcement OR "Claude Code" OR "Opus" OR "Sonnet" OR "Haiku" OR MCP) newer_than:1d -in:sent',
]

DIGEST_EMAIL = os.environ.get("DIGEST_EMAIL", "ekanourin@gmail.com")


# ── Auth ──────────────────────────────────────────────────────────────────────

def get_gmail_service():
    creds_json = os.environ["GMAIL_CREDENTIALS_JSON"]
    token_json = os.environ["GMAIL_TOKEN_JSON"]

    token_data = json.loads(token_json)
    creds_data = json.loads(creds_json)
    client_config = creds_data.get("installed") or creds_data.get("web")

    creds = Credentials(
        token=token_data.get("access_token"),
        refresh_token=token_data["refresh_token"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_config["client_id"],
        client_secret=client_config["client_secret"],
        scopes=SCOPES,
    )
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())

    return build("gmail", "v1", credentials=creds)


# ── Gmail helpers ─────────────────────────────────────────────────────────────

def search_threads(service, query, max_results=25):
    result = service.users().threads().list(
        userId="me", q=query, maxResults=max_results
    ).execute()
    return result.get("threads", [])


def get_thread_content(service, thread_id):
    thread = service.users().threads().get(
        userId="me", threadId=thread_id, format="full"
    ).execute()

    messages = thread.get("messages", [])
    if not messages:
        return None

    msg = messages[-1]  # most recent message in thread
    headers = {h["name"]: h["value"] for h in msg["payload"].get("headers", [])}
    subject = headers.get("Subject", "(no subject)")
    sender = headers.get("From", "unknown")
    date_str = headers.get("Date", "")

    body = extract_body(msg["payload"])
    return {
        "thread_id": thread_id,
        "subject": subject,
        "sender": sender,
        "date": date_str,
        "body": body[:6000],  # cap per email to avoid huge context
    }


def extract_body(payload):
    """Recursively extract plain text from a Gmail message payload."""
    mime_type = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data")

    if body_data and mime_type == "text/plain":
        return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")

    if payload.get("parts"):
        # Prefer plain text, fall back to HTML stripped
        plain = ""
        html = ""
        for part in payload["parts"]:
            result = extract_body(part)
            if part.get("mimeType") == "text/plain" and result:
                plain = result
            elif part.get("mimeType") == "text/html" and result:
                html = result
            elif result:
                plain = plain or result
        if plain:
            return plain
        if html:
            return strip_html(html)

    if body_data and "html" in mime_type:
        raw = base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
        return strip_html(raw)

    return ""


def strip_html(html):
    """Very basic HTML → plain text."""
    text = re.sub(r"<style[^>]*>.*?</style>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<script[^>]*>.*?</script>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"\s{3,}", "\n\n", text)
    return text.strip()


def deduplicate_threads(threads_list):
    seen = set()
    unique = []
    for t in threads_list:
        if t["id"] not in seen:
            seen.add(t["id"])
            unique.append(t)
    return unique


# ── Summarization ─────────────────────────────────────────────────────────────

def summarize_with_claude(emails):
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    email_blocks = []
    for i, e in enumerate(emails, 1):
        email_blocks.append(
            f"--- EMAIL {i} ---\n"
            f"Subject: {e['subject']}\n"
            f"From: {e['sender']}\n"
            f"Date: {e['date']}\n\n"
            f"{e['body']}\n"
        )

    emails_text = "\n".join(email_blocks)

    prompt = f"""You are summarizing a set of emails about Claude and Anthropic for Nourin.
She wants a daily digest that is easy to read, condensed, and clearly sectioned.

Today's date: {datetime.now(timezone.utc).strftime('%B %d, %Y')}

Here are today's relevant emails:

{emails_text}

Create a digest in HTML format. Requirements:
- Beautiful dark-themed HTML email (deep purple-black background, gold accents, cream text)
- CSS inline styles only (no external stylesheets, no <style> blocks with class selectors)
- Header: "Claude & Anthropic Digest" with today's date and count of emails covered
- One section per email — include source/sender, a bold headline, and 3-6 bullet points of key takeaways
- Use color-coded left-border accent per section (vary: gold #c9a84c, purple #7c5cbf, green #3d9e6e, blue #4a86e8, pink #e85d75, orange #ff8c42)
- End with a clean footer
- Total read time should feel like ~5 minutes
- Write for someone who is busy — get to the point, highlight what's actionable or interesting
- Do NOT include any markdown, only valid HTML"""

    message = client.messages.create(
        model="claude-opus-4-8",
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[0].text


# ── Send email ────────────────────────────────────────────────────────────────

def send_digest(service, html_body, email_count):
    today = datetime.now(timezone.utc).strftime("%B %d, %Y")
    subject = f"✦ Claude & Anthropic Digest — {today} ({email_count} emails)"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = DIGEST_EMAIL
    msg["To"] = DIGEST_EMAIL

    # Plain text fallback
    plain = MIMEText(
        f"Claude & Anthropic Digest — {today}\n\n"
        "View this email in an HTML-capable client for best formatting.",
        "plain",
    )
    rich = MIMEText(html_body, "html")
    msg.attach(plain)
    msg.attach(rich)

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    service.users().messages().send(
        userId="me", body={"raw": raw}
    ).execute()
    print(f"Digest sent to {DIGEST_EMAIL} — {email_count} emails summarized.")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("Authenticating with Gmail...")
    service = get_gmail_service()

    print("Searching for Claude & Anthropic emails...")
    all_threads = []
    for query in SEARCH_QUERIES:
        all_threads.extend(search_threads(service, query))

    unique_threads = deduplicate_threads(all_threads)
    print(f"Found {len(unique_threads)} unique threads.")

    if not unique_threads:
        print("No Claude/Anthropic emails today. Skipping digest.")
        return

    emails = []
    for t in unique_threads:
        content = get_thread_content(service, t["id"])
        if content and content["body"].strip():
            emails.append(content)
            print(f"  ✓ {content['subject'][:70]}")

    if not emails:
        print("No readable content found. Skipping digest.")
        return

    print(f"\nSummarizing {len(emails)} emails with Claude...")
    html_body = summarize_with_claude(emails)

    print("Sending digest...")
    send_digest(service, html_body, len(emails))


if __name__ == "__main__":
    main()
