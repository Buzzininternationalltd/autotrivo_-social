"""Threads publishing via the official Threads API.

Required credentials in accounts.json:
    threads_user_id   the Threads user id (not the @handle)
    access_token      a Threads user access token

Publishing is two calls: create a media container, then publish it. Images must
be reachable at a public URL - Threads fetches them itself and will not accept a
file upload, so image posts need image_host configured in config.json.
"""

import time

from .. import imagehost
from .base import Platform, Result, PermanentError, TransientError, request

API = "https://graph.threads.net/v1.0"


class Threads(Platform):
    name = "threads"
    label = "Threads"
    text_limit = 500
    supports_images = True
    supports_video = True
    supports_comment = True
    supports_share = True
    max_images = 20
    # The Threads API covers replying, quoting and reposting. It exposes no
    # like endpoint, so supports_like stays False and like() says why.
    supports_repost = True

    def __init__(self, account, cfg):
        super().__init__(account, cfg)
        self.user_id, self.token = account.require("threads_user_id", "access_token")

    # ------------------------------------------------------------------

    def _get(self, path, **params):
        params["access_token"] = self.token
        return request("GET", f"{API}/{path}", session=self.session, params=params)

    def _post(self, path, data):
        data = dict(data)
        data["access_token"] = self.token
        return request("POST", f"{API}/{path}", session=self.session, data=data)

    def _container(self, **fields):
        fields = {k: v for k, v in fields.items() if v not in (None, "", [])}
        out = self._post(f"{self.user_id}/threads", fields)
        cid = out.get("id")
        if not cid:
            raise PermanentError(f"Threads returned no creation id: {out}")
        return cid

    def _publish_container(self, creation_id, wait=5):
        # Threads needs a moment to fetch remote media before publishing.
        time.sleep(wait)
        out = self._post(f"{self.user_id}/threads_publish", {"creation_id": creation_id})
        mid = out.get("id", "")
        if not mid:
            raise PermanentError(f"Threads publish returned no id: {out}")
        return mid

    def _permalink(self, media_id):
        try:
            data = self._get(media_id, fields="permalink")
            return data.get("permalink", "")
        except (PermanentError, TransientError):
            return ""

    def _host(self, path):
        return imagehost.public_url(path, self.cfg.image_host)

    # ------------------------------------------------------------------

    def verify(self):
        try:
            data = self._get(self.user_id, fields="id,username")
        except (PermanentError, TransientError) as exc:
            return Result.failure(exc)
        return Result.success(
            data.get("id", ""),
            f"https://www.threads.net/@{data.get('username', '')}",
        )

    def publish(self, bundle, ref=""):
        text = self.message_for(bundle)
        images = self.images_for(bundle)

        try:
            if bundle.videos:
                url = self._host(bundle.videos[0])
                cid = self._container(media_type="VIDEO", video_url=url, text=text)
                media_id = self._publish_container(cid, wait=30)
            elif len(images) > 1:
                media_id = self._publish_carousel(images, text)
            elif len(images) == 1:
                url = self._host(images[0])
                cid = self._container(media_type="IMAGE", image_url=url, text=text)
                media_id = self._publish_container(cid)
            else:
                if not text:
                    return Result.skip("nothing to post - no text and no media")
                cid = self._container(media_type="TEXT", text=text)
                media_id = self._publish_container(cid, wait=2)
        except imagehost.HostError as exc:
            return Result.skip(f"image hosting unavailable: {exc}")
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        except OSError as exc:
            return Result.failure(f"cannot read media file: {exc}")

        return Result.success(media_id, self._permalink(media_id))

    def _publish_carousel(self, images, text):
        children = []
        for path in images:
            url = self._host(path)
            children.append(
                self._container(media_type="IMAGE", image_url=url,
                                is_carousel_item="true")
            )
        cid = self._container(
            media_type="CAROUSEL", children=",".join(children), text=text
        )
        return self._publish_container(cid, wait=10)

    def comment(self, remote_id, text):
        """Reply to one of our own threads."""
        if not remote_id:
            return Result.skip("no thread id to reply to")
        try:
            cid = self._container(media_type="TEXT", text=text, reply_to_id=remote_id)
            media_id = self._publish_container(cid, wait=2)
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(media_id)

    # -- engagement ----------------------------------------------------

    def resolve(self, url):
        """Accept a media id. Threads post URLs use a shortcode
        (threads.net/@user/post/ABC123) that the API cannot look up, so those
        are rejected rather than sent as a malformed id."""
        text = str(url or "").strip()
        if not text:
            return ""
        if text.isdigit():
            return text
        if "threads.net" in text or "threads.com" in text:
            return ""
        return ""

    def like(self, target):
        return Result.skip(
            "the Threads API has no like endpoint - reply, quote and repost only"
        )

    def repost(self, target):
        if not target:
            return Result.skip("no thread id to repost")
        try:
            out = self._post(f"{target}/repost", {})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(out.get("id", ""))

    def quote(self, target, text):
        """Repost with our own commentary attached."""
        if not target:
            return Result.skip("no thread id to quote")
        try:
            cid = self._container(media_type="TEXT", text=text, quote_post_id=target)
            media_id = self._publish_container(cid, wait=2)
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(media_id, self._permalink(media_id))

    def share(self, remote_id, url, bundle):
        """Repost one of our own threads."""
        if not remote_id:
            return Result.skip("no thread id to repost")
        try:
            out = self._post(f"{remote_id}/repost", {})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(out.get("id", ""), url)
