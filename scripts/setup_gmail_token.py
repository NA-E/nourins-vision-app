#!/usr/bin/env python3
"""
One-time setup: generates a Gmail OAuth token for use in GitHub Actions.

Run this LOCALLY (not in CI) once to get your token:
  pip install google-auth-oauthlib google-api-python-client
  python scripts/setup_gmail_token.py

Then paste the output JSON into GitHub secret: GMAIL_TOKEN_JSON
"""

import json
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

# Path to the credentials JSON downloaded from Google Cloud Console
# (OAuth 2.0 Client ID → Desktop app → Download JSON)
CREDENTIALS_FILE = "credentials.json"

def main():
    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
    # This opens your browser for the one-time authorization
    creds = flow.run_local_server(port=0)

    token_data = {
        "access_token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes),
    }

    print("\n✓ Success! Copy this JSON into GitHub secret GMAIL_TOKEN_JSON:\n")
    print(json.dumps(token_data, indent=2))

if __name__ == "__main__":
    main()
