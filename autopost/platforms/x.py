"""X (Twitter) publishing via API v2 with OAuth 1.0a user context.

Required credentials in accounts.json:
    api_key, api_secret, access_token, access_token_secret

Note on cost: posting is a write endpoint. The free tier allows a very small
number of posts per month; sustained multi-account posting needs a paid plan.
The client surfaces the 429/403 from X plainly rather than hiding it.
"""

import os
import re

from requests_oauthlib import OAuth1

from .base import Platform, Result, PermanentError, TransientError, request

API = "https://api.x.com/2"
UPLOAD_V2 = "https://api.x.com/2/media/upload"
UPLOAD_V1 = "https://upload.twitter.com/1.1/media/upload.json"

_STATUS_RE = re.compile(r"(?:twitter|x)\.com/[^/]+/status(?:es)?/(\d+)")
_PROFILE_RE = re.compile(r"(?:twitter|x)\.com/@?([A-Za-z0-9_]{1,15})")

_IMAGE_CATEGORY = "tweet_image"
_GIF_CATEGORY = "tweet_gif"
_VIDEO_CATEGORY = "tweet_video"


class X(Platform):
    name = "x"
    label = "X (Twitter)"
    text_limit = 280
    supports_images = True
    supports_video = True
    supports_comment = True
    supports_share = True
    max_images = 4
    supports_like = True
    supports_repost = True
    supports_follow = True

    def __init__(self, account, cfg):
        super().__init__(account, cfg)
        key, secret, token, token_secret = account.require(
            "api_key", "api_secret", "access_token", "access_token_secret"
        )
        self.session.auth = OAuth1(key, secret, token, token_secret)
        self._user_id = account.credentials.get("user_id", "")

    # ------------------------------------------------------------------

    def _category(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext == ".gif":
            return _GIF_CATEGORY
        if ext in (".mp4", ".mov", ".m4v"):
            return _VIDEO_CATEGORY
        return _IMAGE_CATEGORY

    def _upload(self, path):
        """Simple (non-chunked) upload. Good for images and short clips."""
        category = self._category(path)
        with open(path, "rb") as fh:
            payload = fh.read()

        try:
            out = request(
                "POST", UPLOAD_V2, session=self.session,
                files={"media": (os.path.basename(path), payload)},
                data={"media_category": category},
            )
            media_id = (out.get("data") or out).get("id") or (out.get("data") or out).get("media_id_string")
            if media_id:
                return str(media_id)
            self.log.warning("v2 media upload gave no id (%s), trying v1.1", out)
        except PermanentError as exc:
            self.log.warning("v2 media upload rejected (%s), trying v1.1", exc)

        out = request(
            "POST", UPLOAD_V1, session=self.session,
            files={"media": (os.path.basename(path), payload)},
            data={"media_category": category},
        )
        media_id = out.get("media_id_string") or out.get("media_id")
        if not media_id:
            raise PermanentError(f"media upload returned no id: {out}")
        return str(media_id)

    def _me(self):
        if not self._user_id:
            data = request("GET", f"{API}/users/me", session=self.session)
            self._user_id = str((data.get("data") or {}).get("id", ""))
        return self._user_id

    # ------------------------------------------------------------------

    def verify(self):
        try:
            data = request("GET", f"{API}/users/me", session=self.session)
        except (PermanentError, TransientError) as exc:
            return Result.failure(exc)
        me = data.get("data") or {}
        self._user_id = str(me.get("id", ""))
        return Result.success(
            me.get("id", ""), f"https://x.com/{me.get('username', '')}"
        )

    def publish(self, bundle, ref=""):
        text = self.message_for(bundle)
        media_ids = []

        try:
            for path in self.images_for(bundle):
                media_ids.append(self._upload(path))
            if not media_ids and bundle.videos:
                media_ids.append(self._upload(bundle.videos[0]))
        except PermanentError as exc:
            self.log.warning("Media upload failed, posting text only: %s", exc)
        except TransientError as exc:
            self.log.warning("Media upload gave up, posting text only: %s", exc)
        except OSError as exc:
            self.log.warning("Cannot read media file, posting text only: %s", exc)

        if not text and not media_ids:
            return Result.skip("nothing to post - no text and no media")

        payload = {}
        if text:
            payload["text"] = text
        if media_ids:
            payload["media"] = {"media_ids": media_ids}

        try:
            out = request("POST", f"{API}/tweets", session=self.session, json=payload)
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")

        tid = str((out.get("data") or {}).get("id", ""))
        if not tid:
            return Result.failure(f"no tweet id in response: {out}")
        return Result.success(tid, f"https://x.com/i/web/status/{tid}")

    def comment(self, remote_id, text):
        """Reply to one of our own tweets."""
        if not remote_id:
            return Result.skip("no tweet id to reply to")
        payload = {"text": text[: self.text_limit],
                   "reply": {"in_reply_to_tweet_id": str(remote_id)}}
        try:
            out = request("POST", f"{API}/tweets", session=self.session, json=payload)
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(str((out.get("data") or {}).get("id", "")))

    # -- engagement ----------------------------------------------------

    def resolve(self, url):
        """Accept a status URL or a bare id.

        https://x.com/someone/status/1234567890  ->  1234567890
        """
        text = str(url or "").strip()
        if not text:
            return ""
        if text.isdigit():
            return text
        m = _STATUS_RE.search(text)
        return m.group(1) if m else ""

    def like(self, target):
        if not target:
            return Result.skip("no tweet id to like")
        try:
            uid = self._me()
            out = request("POST", f"{API}/users/{uid}/likes", session=self.session,
                          json={"tweet_id": str(target)})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        if (out.get("data") or {}).get("liked"):
            return Result.success(str(target))
        return Result.failure(f"like not confirmed: {out}")

    def repost(self, target):
        """Retweet any post, not only our own - same endpoint as share()."""
        if not target:
            return Result.skip("no tweet id to retweet")
        try:
            uid = self._me()
            out = request("POST", f"{API}/users/{uid}/retweets", session=self.session,
                          json={"tweet_id": str(target)})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        if (out.get("data") or {}).get("retweeted"):
            return Result.success(str(target))
        return Result.failure(f"retweet not confirmed: {out}")

    def follow(self, target):
        """Follow by @handle, profile URL, or numeric user id."""
        if not target:
            return Result.skip("no account to follow")
        try:
            uid = self._me()
            other = self._user_id_for(target)
            if not other:
                return Result.skip(f"could not find an X account for {target!r}")
            out = request("POST", f"{API}/users/{uid}/following", session=self.session,
                          json={"target_user_id": str(other)})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        if (out.get("data") or {}).get("following"):
            return Result.success(str(other))
        return Result.failure(f"follow not confirmed: {out}")

    def _user_id_for(self, target):
        """Resolve @handle / profile URL to a numeric user id."""
        text = str(target).strip()
        if text.isdigit():
            return text
        m = _PROFILE_RE.search(text)
        handle = (m.group(1) if m else text).lstrip("@")
        if not handle:
            return ""
        out = request("GET", f"{API}/users/by/username/{handle}", session=self.session)
        return str((out.get("data") or {}).get("id", ""))

    def share(self, remote_id, url, bundle):
        """Retweet one of our own posts from this account."""
        if not remote_id:
            return Result.skip("no tweet id to retweet")
        try:
            uid = self._me()
            out = request(
                "POST", f"{API}/users/{uid}/retweets", session=self.session,
                json={"tweet_id": str(remote_id)},
            )
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        if (out.get("data") or {}).get("retweeted"):
            return Result.success(str(remote_id), url)
        return Result.failure(f"retweet not confirmed: {out}")
