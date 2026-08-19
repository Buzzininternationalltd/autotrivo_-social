"""Three-legged OAuth 1.0a flow for Tumblr.

Run:  python tools/get_tumblr_token.py

Before running:
1. Register an app at https://www.tumblr.com/oauth/apps
2. Set the "Default callback URL" to exactly:  http://localhost:8731/callback
3. Copy the OAuth Consumer Key and Secret.

The script opens your browser, you approve, and it prints the four values that
go into accounts.json.
"""

import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

from requests_oauthlib import OAuth1Session

REQUEST_URL = "https://www.tumblr.com/oauth/request_token"
AUTH_URL = "https://www.tumblr.com/oauth/authorize"
ACCESS_URL = "https://www.tumblr.com/oauth/access_token"
PORT = 8731
CALLBACK = f"http://localhost:{PORT}/callback"

_result = {}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        params = parse_qs(urlparse(self.path).query)
        _result.update({k: v[0] for k, v in params.items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        ok = "oauth_verifier" in params
        self.wfile.write(
            b"<html><body style='font-family:sans-serif;padding:40px'>"
            + (b"<h2>Authorised.</h2><p>You can close this tab and go back to "
               b"the terminal.</p>" if ok else
               b"<h2>Something went wrong.</h2><p>Check the terminal.</p>")
            + b"</body></html>"
        )

    def log_message(self, *args):
        pass  # keep the console clean


def main():
    print(__doc__)
    key = input("OAuth Consumer Key: ").strip()
    secret = input("OAuth Consumer Secret: ").strip()
    if not (key and secret):
        print("Both values are required.")
        return 1

    session = OAuth1Session(key, client_secret=secret, callback_uri=CALLBACK)

    print("\nRequesting a token from Tumblr...")
    try:
        fetched = session.fetch_request_token(REQUEST_URL)
    except Exception as exc:
        print(f"FAILED: {exc}")
        print("Check the consumer key/secret and that the callback URL on your "
              f"Tumblr app is exactly: {CALLBACK}")
        return 1

    server = HTTPServer(("localhost", PORT), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()

    auth_url = session.authorization_url(AUTH_URL)
    print(f"\nOpening your browser to approve access:\n  {auth_url}\n")
    webbrowser.open(auth_url)
    print("Waiting for you to approve...")
    thread.join(timeout=300)
    server.server_close()

    verifier = _result.get("oauth_verifier")
    if not verifier:
        print("No approval received (timed out after 5 minutes).")
        return 1

    print("Approved. Exchanging for the access token...")
    session = OAuth1Session(
        key, client_secret=secret,
        resource_owner_key=fetched.get("oauth_token"),
        resource_owner_secret=fetched.get("oauth_token_secret"),
        verifier=verifier,
    )
    try:
        tokens = session.fetch_access_token(ACCESS_URL)
    except Exception as exc:
        print(f"FAILED: {exc}")
        return 1

    # Find the blogs this account owns.
    api = OAuth1Session(key, client_secret=secret,
                        resource_owner_key=tokens["oauth_token"],
                        resource_owner_secret=tokens["oauth_token_secret"])
    blogs = []
    try:
        info = api.get("https://api.tumblr.com/v2/user/info", timeout=60).json()
        blogs = [b.get("name") for b in
                 ((info.get("response") or {}).get("user") or {}).get("blogs", [])]
    except Exception as exc:
        print(f"(could not list your blogs: {exc})")

    print("\nYour blogs:", ", ".join(blogs) if blogs else "(none found)")
    blog = blogs[0] if blogs else input("Blog identifier (e.g. myblog): ").strip()
    if blog and "." not in blog:
        blog = f"{blog}.tumblr.com"

    entry = {
        "id": f"tumblr_{blog.split('.')[0]}",
        "platform": "tumblr",
        "label": f"Tumblr {blog}",
        "enabled": True,
        "credentials": {
            "consumer_key": key,
            "consumer_secret": secret,
            "oauth_token": tokens["oauth_token"],
            "oauth_token_secret": tokens["oauth_token_secret"],
            "blog": blog,
        },
        "limits": {"per_day": 12, "min_interval_seconds": 1800},
    }

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(root, "accounts.generated.json")
    existing = {"accounts": []}
    if os.path.isfile(out):
        try:
            with open(out, "r", encoding="utf-8") as fh:
                existing = json.load(fh)
        except (OSError, json.JSONDecodeError):
            pass
    existing.setdefault("accounts", []).append(entry)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(existing, fh, indent=2)

    print(f"\nDone. Entry appended to:\n  {out}")
    print("Copy it into accounts.json.")
    print("\nWARNING: that file contains real tokens. Do not share or commit it.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelled.")
