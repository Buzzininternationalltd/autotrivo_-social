"""Tumblr publishing via API v2 using the Neue Post Format.

Required credentials in accounts.json:
    consumer_key, consumer_secret, oauth_token, oauth_token_secret
    blog             blog identifier, e.g. "myblog.tumblr.com"

Tumblr has no public endpoint for leaving a comment on someone else's post -
its engagement model is the reblog-with-commentary, which is what share() does.
"""

import json
import mimetypes
import os
import re

from requests_oauthlib import OAuth1

from .base import Platform, Result, PermanentError, TransientError, request

API = "https://api.tumblr.com/v2"

# Tumblr has two live post-URL shapes; both give us blog + post id.
#   classic  https://myblog.tumblr.com/post/12345/slug
#   current  https://www.tumblr.com/myblog/12345/slug  (also /blog/view/myblog/12345)
_POST_CLASSIC = re.compile(r"(?:https?://)?([A-Za-z0-9-]+)\.tumblr\.com/post/(\d+)")
_POST_CURRENT = re.compile(
    r"(?:https?://)?(?:www\.)?tumblr\.com/(?:blog/view/)?([A-Za-z0-9-]+)/(\d+)")
_BLOG_RE = re.compile(r"(?:https?://)?([A-Za-z0-9-]+)\.tumblr\.com")


class Tumblr(Platform):
    name = "tumblr"
    label = "Tumblr"
    text_limit = 4000
    supports_images = True
    supports_video = False
    supports_comment = False
    supports_share = True
    max_images = 10
    supports_like = True
    supports_repost = True
    supports_follow = True

    def __init__(self, account, cfg):
        super().__init__(account, cfg)
        key, secret, token, token_secret, blog = account.require(
            "consumer_key", "consumer_secret", "oauth_token",
            "oauth_token_secret", "blog",
        )
        self.session.auth = OAuth1(key, secret, token, token_secret)
        self.blog = blog.strip().rstrip("/")

    # ------------------------------------------------------------------

    def _permalink(self, post_id):
        return f"https://{self.blog}/post/{post_id}"

    def _blocks(self, bundle):
        """Build the NPF content array plus the files to attach."""
        blocks, files = [], {}

        images = self.images_for(bundle)
        for i, path in enumerate(images):
            ident = f"media{i}"
            mime = mimetypes.guess_type(path)[0] or "image/jpeg"
            blocks.append({
                "type": "image",
                "media": [{"type": mime, "identifier": ident}],
            })
            files[ident] = (os.path.basename(path), open(path, "rb"), mime)

        text = bundle.render(limit=self.text_limit, include_link=False,
                             include_tags=False, include_title=False)
        if bundle.title:
            blocks.append({"type": "text", "subtype": "heading1",
                           "text": bundle.title})
        if text:
            blocks.append({"type": "text", "text": text})
        if bundle.link:
            blocks.append({"type": "link", "url": bundle.link})

        return blocks, files

    def _create(self, payload, files=None):
        url = f"{API}/blog/{self.blog}/posts"
        if files:
            parts = {"json": (None, json.dumps(payload), "application/json")}
            parts.update(files)
            out = request("POST", url, session=self.session, files=parts)
        else:
            out = request("POST", url, session=self.session, json=payload)

        resp = out.get("response") or {}
        pid = resp.get("id_string") or resp.get("id") or ""
        if not pid:
            raise PermanentError(f"Tumblr returned no post id: {out}")
        return str(pid)

    @staticmethod
    def _close(files):
        for value in (files or {}).values():
            try:
                value[1].close()
            except Exception:
                pass

    # ------------------------------------------------------------------

    def verify(self):
        try:
            out = request("GET", f"{API}/user/info", session=self.session)
        except (PermanentError, TransientError) as exc:
            return Result.failure(exc)
        blogs = ((out.get("response") or {}).get("user") or {}).get("blogs") or []
        names = [b.get("name", "") for b in blogs]
        if self.blog.split(".")[0] not in names:
            return Result.failure(
                f"token works but blog {self.blog!r} is not in this account "
                f"(available: {', '.join(names) or 'none'})"
            )
        return Result.success(self.blog, f"https://{self.blog}")

    def publish(self, bundle, ref=""):
        blocks, files = self._blocks(bundle)
        if not blocks:
            return Result.skip("nothing to post - no text, media or link")

        payload = {
            "content": blocks,
            "state": "published",
            "tags": ",".join(t.lstrip("#") for t in bundle.tags),
        }
        try:
            pid = self._create(payload, files)
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        except OSError as exc:
            return Result.failure(f"cannot read media file: {exc}")
        finally:
            self._close(files)

        return Result.success(pid, self._permalink(pid))

    def comment(self, remote_id, text):
        return Result.skip(
            "Tumblr has no comment API - use share() to reblog with commentary"
        )

    # -- engagement ----------------------------------------------------

    def resolve(self, url):
        """Accept a Tumblr post URL or a bare id.

        Likes and reblogs both need the owning blog as well as the post id, so
        the id is returned as "blog/postid" and split again by _source().
        """
        text = str(url or "").strip()
        if not text:
            return ""
        if text.isdigit():
            return f"{self.blog}/{text}"
        for pattern in (_POST_CLASSIC, _POST_CURRENT):
            m = pattern.search(text)
            if m:
                blog = m.group(1)
                if "." not in blog:
                    blog = f"{blog}.tumblr.com"
                return f"{blog}/{m.group(2)}"
        return ""

    def _source(self, target):
        """Split "blog/postid", fetch it, and return (blog, id, reblog_key, uuid)."""
        text = str(target or "").strip()
        blog, _, post_id = text.rpartition("/")
        blog = blog or self.blog
        if not post_id:
            return None
        info = request("GET", f"{API}/blog/{blog}/posts", session=self.session,
                       params={"id": post_id, "npf": "true"})
        posts = (info.get("response") or {}).get("posts") or []
        if not posts:
            return None
        src = posts[0]
        uuid = (src.get("blog", {}).get("uuid")
                or (info.get("response") or {}).get("blog", {}).get("uuid"))
        return blog, post_id, src.get("reblog_key"), uuid

    def like(self, target):
        if not target:
            return Result.skip("no post to like")
        try:
            found = self._source(target)
            if not found:
                return Result.skip(f"post {target} not found")
            _blog, post_id, reblog_key, _uuid = found
            if not reblog_key:
                return Result.skip("could not read the reblog key for that post")
            request("POST", f"{API}/user/like", session=self.session,
                    data={"id": post_id, "reblog_key": reblog_key})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(post_id)

    def repost(self, target):
        """Reblog any post to our blog, without added commentary."""
        if not target:
            return Result.skip("no post to reblog")
        try:
            found = self._source(target)
            if not found:
                return Result.skip(f"post {target} not found")
            _blog, post_id, reblog_key, uuid = found
            if not (reblog_key and uuid):
                return Result.skip("could not read the reblog key for that post")
            pid = self._create({
                "parent_tumblr_uuid": uuid,
                "parent_post_id": str(post_id),
                "reblog_key": reblog_key,
                "state": "published",
            })
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(pid, self._permalink(pid))

    def follow(self, target):
        """Follow a blog, by URL or by name."""
        if not target:
            return Result.skip("no blog to follow")
        name = str(target).strip().rstrip("/")
        m = _BLOG_RE.search(name)
        if m:
            name = f"{m.group(1)}.tumblr.com"
        elif "." not in name:
            name = f"{name}.tumblr.com"
        try:
            request("POST", f"{API}/user/follow", session=self.session,
                    data={"url": f"https://{name}"})
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")
        return Result.success(name)

    def share(self, remote_id, url, bundle):
        """Reblog one of our own posts, adding commentary."""
        if not remote_id:
            return Result.skip("no post id to reblog")

        try:
            info = request(
                "GET", f"{API}/blog/{self.blog}/posts", session=self.session,
                params={"id": remote_id, "npf": "true"},
            )
            posts = (info.get("response") or {}).get("posts") or []
            if not posts:
                return Result.skip(f"post {remote_id} not found on {self.blog}")
            src = posts[0]
            reblog_key = src.get("reblog_key")
            parent_uuid = (
                src.get("blog", {}).get("uuid")
                or (info.get("response") or {}).get("blog", {}).get("uuid")
            )
            if not (reblog_key and parent_uuid):
                return Result.skip("could not read reblog key for that post")

            commentary = bundle.fill(self.account.auto_comment)
            payload = {
                "parent_tumblr_uuid": parent_uuid,
                "parent_post_id": str(remote_id),
                "reblog_key": reblog_key,
                "state": "published",
                "tags": ",".join(t.lstrip("#") for t in bundle.tags),
            }
            if commentary:
                payload["content"] = [{"type": "text", "text": commentary}]
            pid = self._create(payload)
        except PermanentError as exc:
            return Result.failure(exc)
        except TransientError as exc:
            return Result.failure(f"gave up after retries: {exc}")

        return Result.success(pid, self._permalink(pid))
