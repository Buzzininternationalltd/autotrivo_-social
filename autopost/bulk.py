"""Building accounts.json in bulk.

The logic lives here rather than in tools/ so both the CLI and the dashboard's
Bulk import button use exactly one implementation - and so it still works from
the packaged EXE, which ships the package but not the tools folder.

How much bulk each platform actually allows, because it is not the same:

  Facebook   One sign-in returns a permanent token for every Page you manage.
  Tumblr     One OAuth token covers every blog on the account.
  Threads    One token per account, lapsing after 60 days.
  Reddit     One script app plus username and password per account.
  X          Its own developer app and paid write quota, per account.
"""

import csv
import json
import os

from . import log

_LOG = log.get("bulk")

# The credentials each platform's client calls account.require() for.
CREDENTIALS = {
    "facebook": ["page_id", "page_access_token"],
    "threads": ["threads_user_id", "access_token"],
    "x": ["api_key", "api_secret", "access_token", "access_token_secret"],
    "tumblr": ["consumer_key", "consumer_secret", "oauth_token",
               "oauth_token_secret", "blog"],
    "reddit": ["client_id", "client_secret", "username", "password"],
}
OPTIONAL_CREDENTIALS = {"reddit": ["user_agent"]}

# Columns that describe the account rather than authenticate it.
PLAIN = ["id", "platform", "label", "enabled", "auto_comment"]
LISTS = ["share_to", "engage_with", "subreddits"]
NUMBERS = ["per_day", "min_interval_seconds"]

LIST_SEPARATOR = "|"


def csv_columns():
    """Every column the importer understands, in a sensible order."""
    seen = list(PLAIN)
    for platform in CREDENTIALS:
        for key in CREDENTIALS[platform] + OPTIONAL_CREDENTIALS.get(platform, []):
            if key not in seen:
                seen.append(key)
    return seen + LISTS + NUMBERS


# ----------------------------------------------------------------------
# accounts.json


def accounts_path(root):
    return os.path.join(root, "accounts.json")


def read_accounts(path):
    if not os.path.isfile(path):
        return {"accounts": []}
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, list):          # a bare list is also valid
        data = {"accounts": data}
    data.setdefault("accounts", [])
    return data


def write_accounts(data, path):
    """Write accounts.json, keeping the previous file as .bak.

    This file holds live tokens, so the copy matters more than it would
    elsewhere - a bad import should never be the only version left.
    """
    backed_up = False
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            previous = fh.read()
        with open(path + ".bak", "w", encoding="utf-8") as fh:
            fh.write(previous)
        backed_up = True
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    _LOG.info("Wrote %d account(s) to %s", len(data.get("accounts", [])), path)
    return backed_up


def merge_entries(data, entries, replace=False):
    """Add *entries*. Returns (added, replaced, skipped).

    Counted separately so a summary cannot claim more accounts than the file
    actually holds - replacing ten entries adds nothing.
    """
    existing = {a.get("id"): i for i, a in enumerate(data["accounts"])}
    added, replaced, skipped = [], [], []
    for entry in entries:
        aid = entry.get("id")
        if aid in existing:
            if replace:
                data["accounts"][existing[aid]] = entry
                if aid not in replaced:
                    replaced.append(aid)
            else:
                skipped.append(aid)
            continue
        existing[aid] = len(data["accounts"])
        data["accounts"].append(entry)
        added.append(aid)
    return added, replaced, skipped


def validate(entry):
    """Return a list of reasons this entry cannot be used, empty if it is fine."""
    platform = str(entry.get("platform", "")).strip().lower()
    if platform not in CREDENTIALS:
        return ["unknown platform %r (expected %s)"
                % (platform, ", ".join(sorted(CREDENTIALS)))]
    problems = []
    if not entry.get("id"):
        problems.append("missing id")
    creds = entry.get("credentials") or {}
    missing = [k for k in CREDENTIALS[platform] if not creds.get(k)]
    if missing:
        problems.append("missing credentials: " + ", ".join(missing))
    return problems


# ----------------------------------------------------------------------
# CSV


def row_to_entry(row):
    """Turn one CSV row into an accounts.json entry.

    Blank cells are dropped rather than written as empty strings, so one wide
    sheet can carry every platform without each entry gaining the other
    platforms' empty credential keys.
    """
    def get(key):
        return (row.get(key) or "").strip()

    platform = get("platform").lower()
    entry = {
        "id": get("id"),
        "platform": platform,
        "label": get("label") or get("id"),
        "enabled": get("enabled").lower() not in ("false", "no", "0"),
    }
    if get("auto_comment"):
        entry["auto_comment"] = get("auto_comment")

    creds = {}
    for key in (CREDENTIALS.get(platform, [])
                + OPTIONAL_CREDENTIALS.get(platform, [])):
        if get(key):
            creds[key] = get(key)
    entry["credentials"] = creds

    for key in ("share_to", "engage_with"):
        if get(key):
            entry[key] = _split(get(key))
    if get("subreddits"):
        entry["options"] = {"subreddits": _split(get("subreddits"))}

    limits = {}
    for key in NUMBERS:
        if get(key):
            try:
                limits[key] = int(get(key))
            except ValueError:
                _LOG.warning("%s: %s is not a number, ignored", entry["id"], key)
    if limits:
        entry["limits"] = limits
    return entry


def _split(value):
    return [v.strip() for v in value.split(LIST_SEPARATOR) if v.strip()]


def read_csv(path):
    """Parse a CSV into (entries, problems).

    problems is [(line_number, id, [reasons])] so the caller can show exactly
    which row to fix. The header is line 1, so data starts at line 2.
    """
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))

    entries, problems = [], []
    for line, row in enumerate(rows, 2):
        if not (row.get("id") or "").strip():
            continue                              # blank spacer row
        entry = row_to_entry(row)
        found = validate(entry)
        if found:
            problems.append((line, entry.get("id") or "(no id)", found))
        else:
            entries.append(entry)
    return entries, problems


def write_template(path):
    """Write a starter CSV with one filled example per credential shape."""
    columns = csv_columns()
    samples = [
        {"id": "fb_page_one", "platform": "facebook", "label": "Page One",
         "page_id": "1234567890", "page_access_token": "EAA...",
         "per_day": "10", "min_interval_seconds": "1800"},
        {"id": "x_main", "platform": "x", "label": "X Main",
         "api_key": "...", "api_secret": "...", "access_token": "...",
         "access_token_secret": "...", "engage_with": "x_second", "per_day": "8"},
        {"id": "rd_one", "platform": "reddit", "label": "Reddit One",
         "client_id": "...", "client_secret": "...", "username": "someuser",
         "password": "...", "subreddits": "smallbusiness|entrepreneur",
         "per_day": "2"},
    ]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for row in samples:
            writer.writerow({c: row.get(c, "") for c in columns})
    return path


def import_csv(csv_path, accounts_file, replace=False):
    """Read a CSV and merge it into accounts.json.

    Returns (added, replaced, skipped, problems). Nothing is written when there
    is nothing to add, so a no-op import never disturbs the existing file.
    """
    entries, problems = read_csv(csv_path)
    data = read_accounts(accounts_file)
    if not entries:
        return [], [], [], problems
    added, replaced, skipped = merge_entries(data, entries, replace=replace)
    if added or replaced:
        write_accounts(data, accounts_file)
    return added, replaced, skipped, problems
