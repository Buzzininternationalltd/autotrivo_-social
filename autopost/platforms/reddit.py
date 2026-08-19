"""Reddit publishing via PRAW.

Required credentials in accounts.json (create a 'script' app at
https://www.reddit.com/prefs/apps):
    client_id, client_secret, username, password, user_agent

Target subreddits come from the bundle's `subreddits:` header, falling back to
`options.subreddits` on the account. Each subreddit is a separate submission,
tracked separately so a failure in one does not re-post to the others.

Reddit's spam filters are the strictest of the five platforms. Post to subs you
actually participate in, respect each sub's self-promotion rules, and keep the
per_day limit low.
"""

import os
import re

from .base import Platform, Result

try:
    import praw
    import prawcore
except ImportError:  # pragma: no cover - praw is an optional install
    praw = None
    prawcore = None

MAX_TITLE = 300

_SUBMISSION_RE = re.compile(r"/comments/([a-z0-9]+)", re.I)
_ID_RE = re.compile(r"[a-z0-9]{4,10}", re.I)
_SUB_RE = re.compile(r"^(?:https?://[^/]*reddit\.com/)?r/([A-Za-z0-9_]+)")
_USER_RE = re.compile(r"^(?:https?://[^/]*reddit\.com/)?u(?:ser)?/([A-Za-z0-9_-]+)")


class Reddit(Platform):
    name = "reddit"
    label = "Reddit"
    text_limit = 40000
    supports_images = True
    supports_video = False
    supports_comment = True
    supports_share = True
    max_images = 20
    # Reddit's engagement idiom is the vote; there is no "repost someone else's
    # submission" action, so supports_repost stays False and repost() skips.
    supports_like = True
    supports_follow = True

    def __init__(self, account, cfg):
        super().__init__(account, cfg)
        if praw is None:
            raise ValueError(
                "The 'praw' package is required for Reddit. Run: pip install praw"
            )
        cid, secret, user, pwd = account.require(
            "client_id", "client_secret", "username", "password"
        )
        self._reddit = praw.Reddit(
            client_id=cid,
            client_secret=secret,
            username=user,
            password=pwd,
            user_agent=account.credentials.get(
                "user_agent", f"windows:autotrivo-social:2.0 (by /u/{user})"
            ),
            check_for_async=False,
        )
        self._reddit.validate_on_submit = True
        self.username = user

    # ------------------------------------------------------------------

    def refs(self, bundle):
        """One submission per subreddit."""
        subs = bundle.subreddits or self.account.options.get("subreddits") or []
        if isinstance(subs, str):
            subs = [s.strip() for s in subs.split(",") if s.strip()]
        return [s.lstrip("/").removeprefix("r/") for s in subs]

    def _title(self, bundle):
        title = bundle.title.strip()
        if not title:
            # Fall back to the first sentence/line of the body.
            first = (bundle.body or "").strip().splitlines()
            title = first[0].strip() if first else ""
        if not title:
            title = os.path.basename(bundle.folder).replace("-", " ").replace("_", " ")
        return title[:MAX_TITLE]

    def _flair_id(self, subreddit, wanted):
        if not wanted:
            return None
        try:
            for tmpl in subreddit.flair.link_templates.user_selectable():
                if tmpl["flair_text"].strip().lower() == wanted.strip().lower():
                    return tmpl["flair_template_id"]
        except Exception as exc:
            self.log.debug("Could not read flair templates: %s", exc)
        return None

    # ------------------------------------------------------------------

    def verify(self):
        try:
            me = self._reddit.user.me()
        except Exception as exc:
            return Result.failure(f"{type(exc).__name__}: {exc}")
        if me is None:
            return Result.failure("authenticated but could not read the account")
        return Result.success(str(me), f"https://www.reddit.com/user/{me}")

    def publish(self, bundle, ref=""):
        if not ref:
            return Result.skip(
                "no subreddit given - add a 'subreddits:' line to post.txt or "
                "options.subreddits to the account"
            )

        title = self._title(bundle)
        images = self.images_for(bundle)
        body = bundle.render(limit=self.text_limit, include_link=True,
                             include_tags=True, include_title=False)

        try:
            sub = self._reddit.subreddit(ref)
            kwargs = {"title": title, "nsfw": bundle.nsfw}
            flair_id = self._flair_id(sub, bundle.flair)
            if flair_id:
                kwargs["flair_id"] = flair_id

            if len(images) > 1:
                submission = sub.submit_gallery(
                    images=[{"image_path": p} for p in images], **kwargs
                )
            elif len(images) == 1:
                submission = sub.submit_image(image_path=images[0], **kwargs)
            elif bundle.link:
                submission = sub.submit(url=bundle.link, **kwargs)
            else:
                submission = sub.submit(selftext=body, **kwargs)
        except Exception as exc:
            return Result.failure(self._explain(exc, ref))

        url = f"https://www.reddit.com{submission.permalink}"
        return Result.success(submission.id, url)

    def comment(self, remote_id, text):
        if not remote_id:
            return Result.skip("no submission id to comment on")
        try:
            submission = self._reddit.submission(id=str(remote_id))
            reply = submission.reply(body=text)
        except Exception as exc:
            return Result.failure(self._explain(exc, ""))
        if reply is None:
            return Result.failure("reply was rejected (likely a spam filter)")
        return Result.success(reply.id, f"https://www.reddit.com{reply.permalink}")

    # -- engagement ----------------------------------------------------

    def resolve(self, url):
        """Accept a submission URL, a t3_ fullname, or a bare id."""
        text = str(url or "").strip()
        if not text:
            return ""
        if text.startswith("t3_"):
            return text[3:]
        m = _SUBMISSION_RE.search(text)
        if m:
            return m.group(1)
        # A bare base36 id, as PRAW itself would accept.
        return text if _ID_RE.fullmatch(text) else ""

    def like(self, target):
        """Upvote a submission. Reddit forbids automated bulk voting - keep the
        per_day limit low and only vote on things you would vote on by hand."""
        if not target:
            return Result.skip("no submission id to upvote")
        try:
            self._reddit.submission(id=str(target)).upvote()
        except Exception as exc:
            return Result.failure(self._explain(exc, ""))
        return Result.success(str(target))

    def follow(self, target):
        """Subscribe to r/<sub>, or add u/<user> as a friend."""
        text = str(target or "").strip().lstrip("/")
        if not text:
            return Result.skip("no subreddit or user to follow")
        m = _SUB_RE.search(text)
        if m:
            try:
                self._reddit.subreddit(m.group(1)).subscribe()
            except Exception as exc:
                return Result.failure(self._explain(exc, m.group(1)))
            return Result.success("r/" + m.group(1))
        m = _USER_RE.search(text)
        if m:
            try:
                self._reddit.redditor(m.group(1)).friend()
            except Exception as exc:
                return Result.failure(self._explain(exc, m.group(1)))
            return Result.success("u/" + m.group(1))
        return Result.skip(f"{target!r} is not a subreddit or user - use r/name or u/name")

    def share(self, remote_id, url, bundle):
        """Crosspost one of our own submissions to another subreddit."""
        targets = self.account.options.get("crosspost_to") or []
        if isinstance(targets, str):
            targets = [t.strip() for t in targets.split(",") if t.strip()]
        targets = [t.lstrip("/").removeprefix("r/") for t in targets]
        if not remote_id:
            return Result.skip("no submission id to crosspost")
        if not targets:
            return Result.skip("no options.crosspost_to configured")

        done, errors = [], []
        source = self._reddit.submission(id=str(remote_id))
        for target in targets:
            try:
                cp = source.crosspost(
                    subreddit=target, title=self._title(bundle)[:MAX_TITLE],
                    send_replies=True,
                )
                done.append(cp.id)
            except Exception as exc:
                errors.append(f"r/{target}: {self._explain(exc, target)}")

        if done and not errors:
            return Result.success(",".join(done), url)
        if done:
            self.log.warning("Some crossposts failed: %s", "; ".join(errors))
            return Result.success(",".join(done), url)
        return Result.failure("; ".join(errors))

    # ------------------------------------------------------------------

    @staticmethod
    def _explain(exc, ref):
        """Turn PRAW's exceptions into something actionable in the log."""
        name = type(exc).__name__
        text = str(exc)
        hints = {
            "SUBREDDIT_NOTALLOWED": "this account is not allowed to post there",
            "NO_TEXT": "the subreddit requires a body or a link",
            "RATELIMIT": "Reddit is rate limiting this account - slow down",
            "SUBREDDIT_REQUIRED": "subreddit name is missing or wrong",
            "IMAGES_NOTALLOWED": "that subreddit does not accept image posts",
            "INVALID_FLAIR_TEMPLATE_ID": "that subreddit requires a valid flair",
            "SUBMIT_VALIDATION_FLAIR_REQUIRED": "that subreddit requires a flair",
            "BANNED_FROM_SUBREDDIT": "this account is banned from that subreddit",
        }
        for code, hint in hints.items():
            if code in text:
                return f"{name}: {text} ({hint})"
        if prawcore and isinstance(exc, prawcore.exceptions.OAuthException):
            return f"{name}: {text} (check client_id/secret/username/password)"
        return f"{name}: {text}"
