"""Shared plumbing for every platform client."""

import random
import time
from dataclasses import dataclass

import requests

from .. import log

_LOG = log.get("http")

DEFAULT_TIMEOUT = 120
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 4


class TransientError(RuntimeError):
    """A failure worth retrying later (rate limit, network blip, 5xx)."""


class PermanentError(RuntimeError):
    """A failure that will not fix itself (bad token, rejected content)."""


@dataclass
class Result:
    ok: bool = False
    remote_id: str = ""
    url: str = ""
    error: str = ""
    skipped: bool = False

    @classmethod
    def success(cls, remote_id="", url=""):
        return cls(ok=True, remote_id=str(remote_id or ""), url=url)

    @classmethod
    def failure(cls, error):
        return cls(ok=False, error=str(error)[:2000])

    @classmethod
    def skip(cls, reason):
        return cls(ok=False, skipped=True, error=str(reason)[:2000])


def request(method, url, *, session=None, expect_json=True, **kwargs):
    """HTTP with retry + exponential backoff on transient failures.

    Honours ``Retry-After`` when the server sends it.
    """
    kwargs.setdefault("timeout", DEFAULT_TIMEOUT)
    caller = session or requests
    last = ""

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = caller.request(method, url, **kwargs)
        except requests.RequestException as exc:
            last = f"{type(exc).__name__}: {exc}"
            if attempt == MAX_ATTEMPTS:
                raise TransientError(last) from exc
            _sleep_backoff(attempt, None, last)
            continue

        if resp.status_code in RETRY_STATUS:
            last = f"HTTP {resp.status_code}: {resp.text[:300]}"
            if attempt == MAX_ATTEMPTS:
                raise TransientError(last)
            _sleep_backoff(attempt, resp.headers.get("Retry-After"), last)
            continue

        if resp.status_code >= 400:
            raise PermanentError(f"HTTP {resp.status_code}: {resp.text[:500]}")

        if not expect_json:
            return resp
        try:
            return resp.json()
        except ValueError:
            raise PermanentError(
                f"Expected JSON from {url} but got: {resp.text[:300]}"
            )

    raise TransientError(last or "request failed")


def _sleep_backoff(attempt, retry_after, reason):
    if retry_after:
        try:
            delay = min(float(retry_after), 300.0)
        except ValueError:
            delay = 2.0 ** attempt
    else:
        delay = (2.0 ** attempt) + random.uniform(0, 1.5)
    _LOG.warning("Retrying in %.1fs (attempt %d) - %s", delay, attempt, reason)
    time.sleep(delay)


class Platform:
    """Base class. Subclasses implement publish/comment/share/verify."""

    name = ""
    label = ""
    text_limit = None          # max characters in the main message
    supports_images = True
    supports_video = False
    supports_comment = True
    supports_share = False
    max_images = 1

    # ---- engagement ----
    # Acting on a post rather than creating one. Each flag is set only where the
    # platform's official API actually exposes the action; where it does not the
    # method below returns a skip that says so, rather than pretending.
    supports_like = False
    supports_repost = False
    supports_follow = False

    def __init__(self, account, cfg):
        self.account = account
        self.cfg = cfg
        self.log = log.get(self.name)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "AutoTrivoSocial/2.0"

    # -- helpers -------------------------------------------------------

    def message_for(self, bundle, include_title=False):
        return bundle.render(
            limit=self.text_limit,
            include_link=True,
            include_tags=True,
            include_title=include_title,
        )

    def images_for(self, bundle):
        if not self.supports_images:
            return []
        return bundle.images[: self.max_images]

    # -- interface -----------------------------------------------------

    def refs(self, bundle):
        """Sub-targets inside this account.

        Most platforms post once per account and return [""]. Reddit overrides
        this to return one entry per subreddit so each submission is tracked
        and retried independently.
        """
        return [""]

    def verify(self):
        """Check the credentials work. Returns Result."""
        raise NotImplementedError

    def publish(self, bundle, ref=""):
        """Publish *bundle* to this account (optionally to sub-target *ref*)."""
        raise NotImplementedError

    def comment(self, remote_id, text):
        """Comment on one of our own posts. Returns Result."""
        return Result.skip(f"{self.name} client does not implement comment")

    def share(self, remote_id, url, bundle):
        """Re-share one of our own posts. Returns Result."""
        return Result.skip(f"{self.name} client does not implement share")

    # -- engagement ----------------------------------------------------
    # `target` is always a platform id as returned by resolve(). These act on
    # any post, ours or someone else's; who is allowed to be a target is the
    # engine's decision, not the client's.

    def resolve(self, url):
        """Turn a post URL into the id this client's methods expect.

        Returns "" when the URL is not one this platform recognises, so the
        caller can report a bad paste instead of sending a malformed request.
        """
        return str(url or "").strip()

    def like(self, target):
        """Like / favourite / upvote a post. Returns Result."""
        return Result.skip(f"{self.label} has no like endpoint in its API")

    def repost(self, target):
        """Repost / retweet / reblog a post as-is. Returns Result."""
        return Result.skip(f"{self.label} has no repost endpoint in its API")

    def follow(self, target):
        """Follow an account, blog or community. Returns Result."""
        return Result.skip(f"{self.label} has no follow endpoint in its API")

    def can(self, action):
        """Whether this client implements *action* ('like'/'repost'/'follow')."""
        return bool(getattr(self, "supports_" + action, False))

    def close(self):
        try:
            self.session.close()
        except Exception:
            pass
