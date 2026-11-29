import json
import os
import pathlib
import sys
from urllib.parse import parse_qs, urlparse
from google_auth_oauthlib.flow import InstalledAppFlow

os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]

def main():
    if len(sys.argv) < 2:
        sys.exit("usage: python -m pipeline.auth <hi|te|en>")
    channel = sys.argv[1]

    flow = InstalledAppFlow.from_client_secrets_file(
        str(ROOT / "client_secret.json"),
        scopes=SCOPES,
        redirect_uri="http://localhost:8080/",
    )
    auth_url, _ = flow.authorization_url(
        prompt="consent",
        access_type="offline",
        include_granted_scopes="true",
    )

    print("\n1. Open this URL in your browser and approve access:\n")
    print(auth_url)
    print("\n2. After approving, your browser will redirect to a localhost page that won't load.")
    print("   Copy the FULL URL from your browser's address bar and paste it below:\n")
    redirected = input("Paste full redirect URL here: ").strip()

    code = parse_qs(urlparse(redirected).query).get("code", [redirected])[0]
    flow.fetch_token(code=code)
    creds = flow.credentials

    if not creds.refresh_token:
        sys.exit("no refresh_token returned — revoke the app's access at https://myaccount.google.com/permissions and retry")

    (ROOT / "tokens").mkdir(exist_ok=True)
    (ROOT / "tokens" / f"yt_{channel}.json").write_text(json.dumps({
        "refresh_token": creds.refresh_token,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": SCOPES,
    }, indent=2), encoding="utf-8")

    print(f"\n✅ SUCCESS: saved tokens/yt_{channel}.json")

if __name__ == "__main__":
    main()
