"""Facebook Page publishing via the Graph API.

Required credentials in accounts.json:
    page_id            numeric id of the Page
    page_access_token  a Page access token (not a user token)

The token needs the pages_manage_posts, pages_read_engagement and
pages_show_list permissions. Use tools/get_meta_tokens.py to mint one.
"""

import os

from .base import Platform, Result, PermanentError, TransientError, request

GRAPH_VERSION = "v21.0"
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"


class FacebookPage(Platform):
    name = "facebook"
    label = "Facebook Page"
    text_limit = 63000
    supports_images = True
    supports_video = True
    supports_comment = True
    supports_share = True
    max_images = 10

    def __init__(self, account, cfg):
        super().__init__(account, cfg)
        self.page_id, self.token = account.require("page_id", "page_access_token")

    # ------------------------------------------------------------------

    def _get(self, path, **params):
        params["access_token"] = self.token
        return request("GET", f"{GRAPH}/{path}", session=self.session, params=params)

    def _post(self, path, data=None, files=None):
        data = dict(data or {})
        data["access_token"] = self.token
        return request(
            "POST", f"{GRAPH}/{path}", session=self.session, data=data, files=files
        )

    def _permalink(self, post_id):
        pid = str(post_id)
        if "_" in pid:
            page, _, story = pid.partition("_")
            return f"https://www.facebook.com/{page}/posts/{story}"
        return f"https://www.facebook.com/{pid}"

    # ------------------------------------------------------------------

    def verify(self):
        try:
            data = self._get(self.page_id, fields="id,name")
        except (PermanentError, TransientError) as exc:
            return Result.failure(exc)
        return Result.success(data.get("id", ""), self._permalink(data.get("id", "")))

    def publish(self, bundle, ref=""):
        images = self.images_for(bundle)
        message = self.message_for(bundle)

        try:
            if bundle.videos and self.supports_video:
                return self._publish_video(bundle.videos[0], message)
            if len(images) > 1:
                return self._publish_multi_photo(images, message)
            if len(images) == 1:
                return self._publish_photo(images[0], message)
            return self._publish_text(message, bundle.link)
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        except OSError as exc:
            return Result.failure(f"cannot read media file: {exc}")

    def _publish_text(self, message, link):
        data = {"message": message}
        if link:
            data["link"] = link
        out = self._post(f"{self.page_id}/feed", data)
        pid = out.get("id", "")
        return Result.success(pid, self._permalink(pid))

    def _publish_photo(self, path, caption):
        with open(path, "rb") as fh:
            out = self._post(
                f"{self.page_id}/photos",
                {"caption": caption},
                files={"source": (os.path.basename(path), fh)},
            )
        # photos returns {id, post_id}; post_id is the feed story we can comment on
        pid = out.get("post_id") or out.get("id", "")
        return Result.success(pid, self._permalink(pid))

    def _publish_multi_photo(self, paths, message):
        media_ids = []
        for path in paths:
            with open(path, "rb") as fh:
                out = self._post(
                    f"{self.page_id}/photos",
                    {"published": "false", "temporary": "true"},
                    files={"source": (os.path.basename(path), fh)},
                )
            if out.get("id"):
                media_ids.append(out["id"])
            else:
                self.log.warning("Upload of %s returned no id", path)

        if not media_ids:
            return Result.failure("none of the photos uploaded")

        data = {"message": message}
        for i, mid in enumerate(media_ids):
            data[f"attached_media[{i}]"] = '{"media_fbid":"%s"}' % mid
        out = self._post(f"{self.page_id}/feed", data)
        pid = out.get("id", "")
        return Result.success(pid, self._permalink(pid))

    def _publish_video(self, path, description):
        with open(path, "rb") as fh:
            out = self._post(
                f"{self.page_id}/videos",
                {"description": description},
                files={"source": (os.path.basename(path), fh)},
            )
        vid = out.get("id", "")
        # Video ids are not feed story ids, so commenting uses the video object.
        return Result.success(vid, f"https://www.facebook.com/{vid}")

    # -- engagement ----------------------------------------------------
    # The Graph API deliberately gives no way to react, like a Page or send a
    # friend request on a user's behalf. That is exactly why the browser-driven
    # FB Engine page exists, so point there rather than failing obscurely.

    _ENGAGE_HINT = ("the Graph API cannot do this on Facebook - use the "
                    "FB Engine page, which drives a real browser profile")

    def like(self, target):
        return Result.skip(self._ENGAGE_HINT)

    def repost(self, target):
        return Result.skip(self._ENGAGE_HINT)

    def follow(self, target):
        return Result.skip(self._ENGAGE_HINT)

    def comment(self, remote_id, text):
        if not remote_id:
            return Result.skip("no post id to comment on")
        try:
            out = self._post(f"{remote_id}/comments", {"message": text})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(out.get("id", ""))

    def share(self, remote_id, url, bundle):
        """Cross-promote one of our own posts on this Page.

        The Graph API has no 'share this post' endpoint for Pages, so this
        publishes a link post pointing at the original story, which is the
        supported equivalent.
        """
        if not url:
            return Result.skip("no permalink to share")
        message = bundle.fill(self.account.auto_comment) or bundle.render(
            limit=self.text_limit, include_link=False
        )
        try:
            out = self._post(f"{self.page_id}/feed", {"message": message, "link": url})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        pid = out.get("id", "")
        return Result.success(pid, self._permalink(pid))
