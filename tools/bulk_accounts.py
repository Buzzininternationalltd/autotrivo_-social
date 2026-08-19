"""Build accounts.json in bulk instead of one entry at a time.

    python tools/bulk_accounts.py template        write a starter CSV
    python tools/bulk_accounts.py csv FILE.csv    import that CSV
    python tools/bulk_accounts.py merge [FILE]    merge a generated JSON
    python tools/bulk_accounts.py tumblr-blogs    one token -> every blog
    python tools/bulk_accounts.py list            what is configured now

Nothing here overwrites an account that already exists; clashing ids are
reported and skipped unless you pass --replace. The previous accounts.json is
always kept as accounts.json.bak.

The work happens in autopost/bulk.py, which the dashboard's Bulk import button
uses too - one implementation, whether you drive it from here or from the app.

How much bulk each platform actually allows, because it is not the same:

  Facebook   Best case. One sign-in returns a permanent token for every Page
             you manage - run tools/get_meta_tokens.py, then `merge` the file
             it writes. No per-page setup at all.
  Tumblr     One OAuth token covers every blog on the account, so `tumblr-blogs`
             turns a single authorisation into one entry per blog.
  Threads    One token per Threads account, and they lapse after 60 days. Bulk
             means repeating the exchange per account and refreshing on time.
  Reddit     One script app plus username and password per account. Cheap to
             set up, but Reddit's filters are the harshest - keep per_day at
             1-3 and expect trouble if you run many new accounts at once.
  X          The expensive one. Every account needs its own developer app and
             its own OAuth tokens, and posting is a paid endpoint, so bulk on X
             is a billing decision before it is a technical one.
"""

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from autopost import bulk  # noqa: E402


def accounts_file(args):
    return (os.path.abspath(args.accounts) if args.accounts
            else bulk.accounts_path(ROOT))


def report(added, replaced, skipped, problems, data):
    for line, aid, reasons in problems:
        where = "line %d " % line if line else ""
        print("  SKIP %s(%s): %s" % (where, aid, "; ".join(reasons)))
    for aid in skipped:
        print("  SKIP %s: already in accounts.json (use --replace to overwrite)" % aid)
    if not (added or replaced):
        print("\nNothing changed.")
        return False
    if added:
        print("\nAdded %d account(s): %s" % (len(added), ", ".join(added)))
    if replaced:
        print("Replaced %d account(s): %s" % (len(replaced), ", ".join(replaced)))
    print("Total accounts now: %d" % len(data["accounts"]))
    return True


# ----------------------------------------------------------------------


def cmd_template(args):
    path = bulk.write_template(
        args.out or os.path.join(ROOT, "accounts.template.csv"))
    print("Wrote %s" % path)
    print("\nOne row per account. Leave every column you do not need blank.")
    print("Lists (share_to, engage_with, subreddits) are separated with |")
    print("\nThen:  python tools/bulk_accounts.py csv %s" % os.path.basename(path))
    print("\nOnce filled in that file holds real tokens. It is gitignored, and")
    print("worth deleting after the import.")


def cmd_csv(args):
    if not os.path.isfile(args.file):
        sys.exit("No such file: %s" % args.file)
    target = accounts_file(args)
    print("Importing %s\n       -> %s" % (args.file, target))
    added, replaced, skipped, problems = bulk.import_csv(
        args.file, target, replace=args.replace)
    data = bulk.read_accounts(target)
    if report(added, replaced, skipped, problems, data):
        print("\nCheck them with:  python -m autopost verify")


def cmd_merge(args):
    import json

    path = args.file or os.path.join(ROOT, "accounts.generated.json")
    if not os.path.isfile(path):
        sys.exit("No such file: %s\n(run tools/get_meta_tokens.py first)" % path)
    with open(path, "r", encoding="utf-8") as fh:
        incoming = json.load(fh)
    entries = incoming.get("accounts") if isinstance(incoming, dict) else incoming
    if not entries:
        sys.exit("That file holds no account entries.")

    good, problems = [], []
    for entry in entries:
        found = bulk.validate(entry)
        if found:
            problems.append((0, entry.get("id") or "(no id)", found))
        else:
            good.append(entry)

    target = accounts_file(args)
    data = bulk.read_accounts(target)
    added, replaced, skipped = bulk.merge_entries(data, good, replace=args.replace)
    if added or replaced:
        bulk.write_accounts(data, target)
    report(added, replaced, skipped, problems, data)


def cmd_tumblr_blogs(args):
    """One Tumblr authorisation covers every blog on that account."""
    import requests
    from requests_oauthlib import OAuth1

    ck = args.consumer_key or input("Consumer key: ").strip()
    cs = args.consumer_secret or input("Consumer secret: ").strip()
    tok = args.oauth_token or input("OAuth token: ").strip()
    ts = args.oauth_token_secret or input("OAuth token secret: ").strip()
    if not all([ck, cs, tok, ts]):
        sys.exit("All four values are required. Run tools/get_tumblr_token.py first.")

    resp = requests.get("https://api.tumblr.com/v2/user/info",
                        auth=OAuth1(ck, cs, tok, ts), timeout=60)
    if resp.status_code >= 400:
        sys.exit("Tumblr rejected that: %s" % resp.text[:400])
    blogs = ((resp.json().get("response") or {}).get("user") or {}).get("blogs") or []
    if not blogs:
        sys.exit("No blogs on that account.")

    entries = []
    for blog in blogs:
        name = blog.get("name") or ""
        host = (blog.get("url") or "").replace("https://", "").replace(
            "http://", "").rstrip("/") or ("%s.tumblr.com" % name)
        print("  %-28s %s" % (name, host))
        entries.append({
            "id": "tumblr_%s" % name,
            "platform": "tumblr",
            "label": blog.get("title") or name,
            "enabled": True,
            "credentials": {
                "consumer_key": ck, "consumer_secret": cs,
                "oauth_token": tok, "oauth_token_secret": ts, "blog": host,
            },
            "limits": {"per_day": 12, "min_interval_seconds": 1800},
        })

    # Every blog on one account can boost the others for free.
    ids = [e["id"] for e in entries]
    for entry in entries:
        others = [i for i in ids if i != entry["id"]]
        if others:
            entry["engage_with"] = others

    target = accounts_file(args)
    data = bulk.read_accounts(target)
    added, replaced, skipped = bulk.merge_entries(data, entries, replace=args.replace)
    if added or replaced:
        bulk.write_accounts(data, target)
    if report(added, replaced, skipped, [], data):
        print("All %d blog(s) came from one authorisation." % len(entries))


def cmd_list(args):
    data = bulk.read_accounts(accounts_file(args))
    accounts = data["accounts"]
    if not accounts:
        print("No accounts configured yet.")
        return
    if data.get("defaults"):
        print("A defaults block is present - it applies to every account.\n")
    counts = {}
    print("%-24s %-9s %-26s %s" % ("id", "platform", "label", "enabled"))
    print("-" * 72)
    for a in accounts:
        counts[a.get("platform")] = counts.get(a.get("platform"), 0) + 1
        print("%-24s %-9s %-26s %s" % (str(a.get("id", ""))[:24],
                                       a.get("platform", ""),
                                       str(a.get("label", ""))[:26],
                                       a.get("enabled", True)))
    print("-" * 72)
    print("%d account(s): %s" % (len(accounts), ", ".join(
        "%s %d" % (k, v) for k, v in sorted(counts.items()))))


def main(argv=None):
    tail = __doc__.split("How much bulk", 1)
    parser = argparse.ArgumentParser(
        description="Bulk account management for AutoTrivo Social.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("How much bulk" + tail[1]) if len(tail) > 1 else "",
    )
    parser.add_argument("--accounts", metavar="PATH",
                        help="use this file instead of accounts.json")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("template", help="write a starter CSV")
    p.add_argument("--out")
    p.set_defaults(func=cmd_template)

    p = sub.add_parser("csv", help="import accounts from a CSV")
    p.add_argument("file")
    p.add_argument("--replace", action="store_true",
                   help="overwrite entries whose id already exists")
    p.set_defaults(func=cmd_csv)

    p = sub.add_parser("merge", help="merge accounts.generated.json")
    p.add_argument("file", nargs="?")
    p.add_argument("--replace", action="store_true")
    p.set_defaults(func=cmd_merge)

    p = sub.add_parser("tumblr-blogs", help="one Tumblr token -> every blog")
    for flag in ("consumer_key", "consumer_secret", "oauth_token",
                 "oauth_token_secret"):
        p.add_argument("--" + flag.replace("_", "-"), dest=flag)
    p.add_argument("--replace", action="store_true")
    p.set_defaults(func=cmd_tumblr_blogs)

    p = sub.add_parser("list", help="show what is configured")
    p.set_defaults(func=cmd_list)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
