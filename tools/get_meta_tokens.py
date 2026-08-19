"""Mint long-lived Facebook Page tokens and Threads tokens.

Run:  python tools/get_meta_tokens.py

Facebook Pages
--------------
1. Create an app at https://developers.facebook.com/apps (type: Business).
2. Add the "Facebook Login" product.
3. Open https://developers.facebook.com/tools/explorer/
   - pick your app
   - Permissions: pages_show_list, pages_read_engagement, pages_manage_posts
   - press "Generate Access Token" and approve the Pages you manage
4. Copy that short-lived USER token and paste it here. This script exchanges it
   for a long-lived one and then prints a permanent token for every Page.

Threads
-------
1. In the same app add the "Threads API" product (or create a Threads app).
2. Permissions: threads_basic, threads_content_publish, threads_manage_replies.
3. Use the dashboard's "Generate access token" button for your Threads user.
4. Paste that token here to exchange it for a 60-day token.

Threads tokens expire after 60 days - re-run this script with option 3 to
refresh them before they lapse.
"""

import json
import os
import sys

import requests

GRAPH = "https://graph.facebook.com/v21.0"
THREADS = "https://graph.threads.net"


def ask(prompt, secret=False):
    value = input(prompt).strip()
    if not value:
        print("  (nothing entered)")
    return value


def facebook_pages():
    print("\n--- Facebook Page tokens ---")
    app_id = ask("App ID: ")
    app_secret = ask("App Secret: ")
    short = ask("Short-lived USER token from Graph API Explorer: ")
    if not (app_id and app_secret and short):
        print("All three values are required.")
        return []

    print("\nExchanging for a long-lived user token...")
    r = requests.get(f"{GRAPH}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": short,
    }, timeout=60)
    if r.status_code >= 400:
        print("FAILED:", r.text)
        return []
    long_token = r.json().get("access_token", "")
    print("  got long-lived user token")

    print("Fetching your Pages...")
    r = requests.get(f"{GRAPH}/me/accounts", params={
        "access_token": long_token,
        "fields": "id,name,access_token",
        "limit": 100,
    }, timeout=60)
    if r.status_code >= 400:
        print("FAILED:", r.text)
        return []

    pages = r.json().get("data", [])
    if not pages:
        print("  No Pages returned. Check that you granted pages_show_list and "
              "selected your Pages when generating the token.")
        return []

    entries = []
    for p in pages:
        slug = "".join(c for c in p["name"].lower().replace(" ", "_")
                       if c.isalnum() or c == "_")[:24] or p["id"]
        print(f"\n  {p['name']}  (id {p['id']})")
        print(f"    token: {p['access_token'][:24]}...")
        entries.append({
            "id": f"fb_{slug}",
            "platform": "facebook",
            "label": p["name"],
            "enabled": True,
            "credentials": {
                "page_id": p["id"],
                "page_access_token": p["access_token"],
            },
            "auto_comment": "Read the full article: {link}\n{tags}",
            "limits": {"per_day": 10, "min_interval_seconds": 1800},
        })
    return entries


def threads_token():
    print("\n--- Threads token ---")
    app_secret = ask("Threads App Secret: ")
    short = ask("Short-lived Threads user token: ")
    if not (app_secret and short):
        print("Both values are required.")
        return []

    print("\nExchanging for a 60-day token...")
    r = requests.get(f"{THREADS}/access_token", params={
        "grant_type": "th_exchange_token",
        "client_secret": app_secret,
        "access_token": short,
    }, timeout=60)
    if r.status_code >= 400:
        print("FAILED:", r.text)
        return []
    data = r.json()
    token = data.get("access_token", "")
    print(f"  token valid for about {int(data.get('expires_in', 0)) // 86400} days")

    r = requests.get(f"{THREADS}/v1.0/me", params={
        "fields": "id,username", "access_token": token}, timeout=60)
    if r.status_code >= 400:
        print("FAILED to read your Threads profile:", r.text)
        return []
    me = r.json()
    print(f"  account: @{me.get('username')}  (id {me.get('id')})")

    return [{
        "id": f"threads_{me.get('username', 'main')}",
        "platform": "threads",
        "label": f"Threads @{me.get('username')}",
        "enabled": True,
        "credentials": {
            "threads_user_id": me.get("id", ""),
            "access_token": token,
        },
        "auto_comment": "{link}",
        "limits": {"per_day": 15, "min_interval_seconds": 1200},
    }]


def refresh_threads():
    print("\n--- Refresh a Threads token ---")
    print("Use this before your current 60-day token expires.")
    token = ask("Current long-lived Threads token: ")
    if not token:
        return []
    r = requests.get(f"{THREADS}/refresh_access_token", params={
        "grant_type": "th_refresh_token", "access_token": token}, timeout=60)
    if r.status_code >= 400:
        print("FAILED:", r.text)
        return []
    data = r.json()
    print(f"\nNew token: {data.get('access_token')}")
    print(f"Valid for about {int(data.get('expires_in', 0)) // 86400} days")
    print("\nPaste it into accounts.json (or your THREADS_TOKEN env var).")
    return []


def write_snippet(entries):
    if not entries:
        return
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(root, "accounts.generated.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"accounts": entries}, fh, indent=2)
    print(f"\nWrote {len(entries)} account entr(ies) to:\n  {out}")
    print("Copy the entries you want into accounts.json.")
    print("\nWARNING: that file contains real tokens. Do not share or commit it.")


def main():
    print(__doc__)
    print("What do you want to do?")
    print("  1) Get Facebook Page tokens")
    print("  2) Get a Threads token")
    print("  3) Refresh an existing Threads token")
    print("  4) Facebook and Threads")
    choice = input("\nChoice [1-4]: ").strip()

    entries = []
    if choice == "1":
        entries = facebook_pages()
    elif choice == "2":
        entries = threads_token()
    elif choice == "3":
        refresh_threads()
        return 0
    elif choice == "4":
        entries = facebook_pages() + threads_token()
    else:
        print("Not a valid choice.")
        return 1

    write_snippet(entries)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelled.")
