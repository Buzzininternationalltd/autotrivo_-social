"""Configuration loading.

Two files live next to the project root:

  config.json    - general settings (folders, intervals, image host)
  accounts.json  - one entry per posting target (page / account / blog / sub)

Any string value may reference an environment variable with ``${NAME}`` so that
real tokens can be kept out of the JSON files.
"""

import json
import os
import re
from dataclasses import dataclass, field

from . import log

_LOG = log.get("config")
_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

PLATFORMS = ("facebook", "threads", "x", "tumblr", "reddit")


def _expand(value):
    """Recursively replace ${ENV_VAR} references inside strings."""
    if isinstance(value, str):
        def sub(m):
            name = m.group(1)
            got = os.environ.get(name)
            if got is None:
                _LOG.warning("Environment variable %s is not set", name)
                return ""
            return got
        return _ENV_RE.sub(sub, value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    return value


@dataclass
class Limits:
    """Throttling for a single target."""

    per_day: int = 25
    min_interval_seconds: int = 900

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(
            per_day=int(d.get("per_day", 25)),
            min_interval_seconds=int(d.get("min_interval_seconds", 900)),
        )


@dataclass
class Engagement:
    """How the automatic like / repost / follow actions behave.

    The default is deliberately conservative: engagement between accounts you
    own runs by itself, while anything touching a stranger's post waits in the
    Approvals queue. Automated engagement on third-party posts is what every one
    of these platforms classifies as spam, and the penalty lands on the domain,
    not just the account - see the README.
    """

    enabled: bool = True
    # Like / repost your own new posts from your other accounts.
    own_accounts: bool = True
    # Fire on someone else's post without a human pressing Approve. Off.
    third_party_auto: bool = False
    actions: list = field(default_factory=lambda: ["like", "repost"])
    # Separate cap from posting - engagement is cheap, posts are not.
    per_day: int = 50
    min_interval_seconds: int = 60

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        actions = d.get("actions")
        if isinstance(actions, str):
            actions = [a.strip() for a in actions.split(",") if a.strip()]
        actions = [a for a in (actions or ["like", "repost"])
                   if a in ("like", "repost", "follow")]
        return cls(
            enabled=bool(d.get("enabled", True)),
            own_accounts=bool(d.get("own_accounts", True)),
            third_party_auto=bool(d.get("third_party_auto", False)),
            actions=actions,
            per_day=int(d.get("per_day", 50)),
            min_interval_seconds=int(d.get("min_interval_seconds", 60)),
        )


@dataclass
class Account:
    """A single place we can publish to."""

    id: str
    platform: str
    label: str
    enabled: bool = True
    credentials: dict = field(default_factory=dict)
    # Template for the automatic first comment on our own post.
    # Placeholders: {link} {tags} {title} {body}
    auto_comment: str = ""
    # Other account ids that should re-share whatever this account posts.
    share_to: list = field(default_factory=list)
    # Other account ids whose new posts this account should like / repost.
    # Empty and engagement.own_accounts is on -> falls back to share_to.
    engage_with: list = field(default_factory=list)
    limits: Limits = field(default_factory=Limits)
    # Platform specific extras (e.g. reddit flair, subreddit list)
    options: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d):
        platform = str(d.get("platform", "")).strip().lower()
        if platform not in PLATFORMS:
            raise ValueError(
                f"account {d.get('id')!r}: unknown platform {platform!r}; "
                f"expected one of {', '.join(PLATFORMS)}"
            )
        if not d.get("id"):
            raise ValueError(f"account on platform {platform} is missing an 'id'")
        return cls(
            id=str(d["id"]),
            platform=platform,
            label=str(d.get("label") or d["id"]),
            enabled=bool(d.get("enabled", True)),
            credentials=dict(d.get("credentials") or {}),
            auto_comment=str(d.get("auto_comment") or ""),
            share_to=list(d.get("share_to") or []),
            engage_with=list(d.get("engage_with") or []),
            limits=Limits.from_dict(d.get("limits")),
            options=dict(d.get("options") or {}),
        )

    def require(self, *keys):
        """Return the named credentials, raising if any are blank."""
        missing = [k for k in keys if not self.credentials.get(k)]
        if missing:
            raise ValueError(
                f"account {self.id!r} ({self.platform}) is missing credentials: "
                + ", ".join(missing)
            )
        return [self.credentials[k] for k in keys]


@dataclass
class ImageHost:
    """Where to put local images that a platform can only accept as a URL."""

    provider: str = "none"       # none | base_url | catbox | imgur
    base_url: str = ""           # used when provider == base_url
    imgur_client_id: str = ""

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(
            provider=str(d.get("provider", "none")).lower(),
            base_url=str(d.get("base_url", "")).rstrip("/"),
            imgur_client_id=str(d.get("imgur_client_id", "")),
        )


@dataclass
class Config:
    root: str
    content_folder: str = "content"
    data_folder: str = "data"
    log_folder: str = "logs"
    interval_min_seconds: int = 1800
    interval_max_seconds: int = 5400
    # Pause between two targets inside one content bundle.
    target_gap_seconds: int = 20
    dry_run: bool = True
    # Stop the whole run after this many successful publishes (0 = unlimited).
    max_posts_per_run: int = 0
    image_host: ImageHost = field(default_factory=ImageHost)
    engagement: Engagement = field(default_factory=Engagement)
    accounts: list = field(default_factory=list)

    @property
    def content_path(self):
        return os.path.join(self.root, self.content_folder)

    @property
    def data_path(self):
        return os.path.join(self.root, self.data_folder)

    @property
    def log_path(self):
        return os.path.join(self.root, self.log_folder)

    @property
    def db_path(self):
        return os.path.join(self.data_path, "state.sqlite3")

    def account(self, account_id):
        for a in self.accounts:
            if a.id == account_id:
                return a
        return None

    def enabled_accounts(self, platforms=None):
        out = []
        for a in self.accounts:
            if not a.enabled:
                continue
            if platforms and a.platform not in platforms:
                continue
            out.append(a)
        return out


def apply_defaults(entry, defaults):
    """Fill an account entry from the `defaults` block.

    Bulk files hold a hundred near-identical entries, so the shared half lives
    once at the top. Order of precedence, weakest first:

        defaults              -> applies to every account
        defaults[platform]    -> applies to that platform only
        the entry itself      -> always wins

    Dicts (credentials, options, limits) merge key by key so a default cap can
    be kept while one account overrides just `per_day`.
    """
    if not defaults:
        return entry
    platform = str(entry.get("platform", "")).strip().lower()
    layers = [{k: v for k, v in defaults.items() if k not in PLATFORMS},
              defaults.get(platform) or {},
              entry]

    out = {}
    for layer in layers:
        for key, value in layer.items():
            if isinstance(value, dict) and isinstance(out.get(key), dict):
                merged = dict(out[key])
                merged.update(value)
                out[key] = merged
            else:
                out[key] = value
    return out


def load(root, config_name="config.json", accounts_name="accounts.json"):
    """Read config.json + accounts.json from *root*."""
    root = os.path.abspath(root)
    cfg_file = os.path.join(root, config_name)
    acc_file = os.path.join(root, accounts_name)

    raw = {}
    if os.path.isfile(cfg_file):
        with open(cfg_file, "r", encoding="utf-8") as fh:
            raw = _expand(json.load(fh))
    else:
        _LOG.warning("No %s found, using defaults", config_name)

    accounts = []
    if os.path.isfile(acc_file):
        with open(acc_file, "r", encoding="utf-8") as fh:
            data = _expand(json.load(fh))
        if isinstance(data, dict):
            entries = data.get("accounts")
            defaults = data.get("defaults") or {}
        else:
            entries, defaults = data, {}
        for entry in entries or []:
            try:
                accounts.append(Account.from_dict(apply_defaults(entry, defaults)))
            except ValueError as exc:
                _LOG.error("Skipping bad account entry: %s", exc)
        if defaults:
            _LOG.info("Applied defaults to %d account(s)", len(accounts))
    else:
        _LOG.warning("No %s found - nothing to post to yet", accounts_name)

    cfg = Config(
        root=root,
        content_folder=raw.get("content_folder", "content"),
        data_folder=raw.get("data_folder", "data"),
        log_folder=raw.get("log_folder", "logs"),
        interval_min_seconds=int(raw.get("interval_min_seconds", 1800)),
        interval_max_seconds=int(raw.get("interval_max_seconds", 5400)),
        target_gap_seconds=int(raw.get("target_gap_seconds", 20)),
        dry_run=bool(raw.get("dry_run", True)),
        max_posts_per_run=int(raw.get("max_posts_per_run", 0)),
        image_host=ImageHost.from_dict(raw.get("image_host")),
        engagement=Engagement.from_dict(raw.get("engagement")),
        accounts=accounts,
    )
    if cfg.interval_max_seconds < cfg.interval_min_seconds:
        cfg.interval_max_seconds = cfg.interval_min_seconds
    os.makedirs(cfg.data_path, exist_ok=True)
    os.makedirs(cfg.log_path, exist_ok=True)
    return cfg


def save_settings(cfg, config_name="config.json"):
    """Persist the non-secret half of the config (what the GUI edits)."""
    out = {
        "content_folder": cfg.content_folder,
        "data_folder": cfg.data_folder,
        "log_folder": cfg.log_folder,
        "interval_min_seconds": cfg.interval_min_seconds,
        "interval_max_seconds": cfg.interval_max_seconds,
        "target_gap_seconds": cfg.target_gap_seconds,
        "dry_run": cfg.dry_run,
        "max_posts_per_run": cfg.max_posts_per_run,
        "image_host": {
            "provider": cfg.image_host.provider,
            "base_url": cfg.image_host.base_url,
            "imgur_client_id": cfg.image_host.imgur_client_id,
        },
        "engagement": {
            "enabled": cfg.engagement.enabled,
            "own_accounts": cfg.engagement.own_accounts,
            "third_party_auto": cfg.engagement.third_party_auto,
            "actions": list(cfg.engagement.actions),
            "per_day": cfg.engagement.per_day,
            "min_interval_seconds": cfg.engagement.min_interval_seconds,
        },
    }
    path = os.path.join(cfg.root, config_name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    _LOG.info("Saved settings to %s", path)
