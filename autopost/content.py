"""Content bundles read from disk.

Layout - one folder per post:

    content/
        post-001/
            image.jpg
            photo2.png
            post.txt
        post-002/
            clip.mp4
            post.json

``post.txt`` is a small header block followed by ``---`` and the body::

    title: 10 Places You Must See
    link: https://example.com/places
    tags: #travel #photography
    targets: facebook, threads, x, tumblr, reddit
    subreddits: travel, solotravel
    comment: Full guide here: {link} {tags}
    ---
    Here is the caption that goes in the post body.
    Blank lines are preserved.

Every header is optional. A ``post.txt`` with no ``---`` is treated as pure
body text. ``post.json`` may be used instead with the same field names.
"""

import hashlib
import json
import os
import re
from dataclasses import dataclass, field

from . import log

_LOG = log.get("content")

IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".avi", ".mkv")
TEXT_NAMES = ("post.txt", "post.json", "content.txt", "caption.txt")

_HEADER_KEYS = {
    "title", "link", "url", "tags", "hashtags", "targets", "platforms",
    "subreddits", "subreddit", "comment", "first_comment", "flair", "nsfw",
}


def _split_list(value):
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in re.split(r"[,\n]", str(value or "")) if p.strip()]


def _normalise_tags(value):
    """Accept '#a #b', 'a, b' or ['a', '#b'] and return ['#a', '#b']."""
    if isinstance(value, (list, tuple)):
        parts = [str(v) for v in value]
    else:
        parts = re.split(r"[\s,]+", str(value or ""))
    out = []
    for p in parts:
        p = p.strip().lstrip("#").strip()
        if not p:
            continue
        tag = "#" + re.sub(r"[^0-9A-Za-z_ঀ-৿]", "", p)
        if len(tag) > 1 and tag not in out:
            out.append(tag)
    return out


def _parse_post_txt(text):
    """Split the optional header block from the body."""
    fields, body = {}, text

    if "---" in text:
        head, _, rest = text.partition("---")
        # Only treat it as a header block if the part before --- looks like
        # 'key: value' lines. Otherwise the --- is just part of the caption.
        lines = [ln for ln in head.splitlines() if ln.strip()]
        looks_like_header = bool(lines) and all(
            re.match(r"^\s*[A-Za-z_]+\s*:", ln) for ln in lines
        )
        if looks_like_header:
            for ln in lines:
                key, _, val = ln.partition(":")
                key = key.strip().lower()
                if key in _HEADER_KEYS:
                    fields[key] = val.strip()
                else:
                    _LOG.warning("Ignoring unknown header %r", key)
            body = rest
    return fields, body.strip()


@dataclass
class Bundle:
    """One unit of content ready to be published."""

    key: str
    folder: str
    title: str = ""
    body: str = ""
    link: str = ""
    tags: list = field(default_factory=list)
    targets: list = field(default_factory=list)     # empty = all enabled
    subreddits: list = field(default_factory=list)
    comment_template: str = ""
    flair: str = ""
    nsfw: bool = False
    images: list = field(default_factory=list)
    videos: list = field(default_factory=list)

    @property
    def tag_string(self):
        return " ".join(self.tags)

    @property
    def has_media(self):
        return bool(self.images or self.videos)

    def wants(self, account):
        """True if this bundle should go to *account*."""
        if not self.targets:
            return True
        wanted = {t.lower() for t in self.targets}
        return account.id.lower() in wanted or account.platform in wanted

    def fill(self, template):
        """Expand {link} {tags} {title} {body} inside a template string."""
        if not template:
            return ""
        return (
            template.replace("{link}", self.link)
            .replace("{tags}", self.tag_string)
            .replace("{title}", self.title)
            .replace("{body}", self.body)
        ).strip()

    def render(self, limit=None, include_link=True, include_tags=True,
               include_title=False):
        """Build the message text, trimming the body to fit *limit* chars.

        Link and hashtags are protected - when space runs out the body is
        shortened rather than the link being dropped, because the link is the
        whole point of the post.
        """
        head = self.title.strip() if include_title and self.title else ""
        body = self.body.strip()
        tail_parts = []
        if include_link and self.link:
            tail_parts.append(self.link)
        if include_tags and self.tags:
            tail_parts.append(self.tag_string)
        tail = "\n\n".join(tail_parts)

        def join(b):
            chunks = [c for c in (head, b, tail) if c]
            return "\n\n".join(chunks)

        text = join(body)
        if limit is None or len(text) <= limit:
            return text

        # Reserve room for head + tail + separators, then clip the body.
        overhead = len(join(""))
        room = limit - overhead - 1  # -1 for the ellipsis
        if room <= 0:
            # Even without a body it does not fit; drop tags first, then title.
            if include_tags and self.tags:
                return self.render(limit, include_link, False, include_title)
            if include_title and head:
                return self.render(limit, include_link, include_tags, False)
            return text[:limit]
        clipped = body[:room].rstrip()
        # Avoid cutting mid-word when we reasonably can.
        if " " in clipped[-20:]:
            clipped = clipped[: clipped.rfind(" ")].rstrip()
        return join(clipped + "…")


def _read_bundle(folder):
    name = os.path.basename(folder.rstrip("\\/"))
    fields, body = {}, ""

    try:
        entries = sorted(os.listdir(folder))
    except OSError as exc:
        _LOG.error("Cannot read %s: %s", folder, exc)
        return None

    lower = {e.lower(): e for e in entries}
    text_file = next((lower[n] for n in TEXT_NAMES if n in lower), None)

    if text_file:
        path = os.path.join(folder, text_file)
        try:
            raw = open(path, "r", encoding="utf-8-sig").read()
        except OSError as exc:
            _LOG.error("Cannot read %s: %s", path, exc)
            raw = ""
        if text_file.lower().endswith(".json"):
            try:
                data = json.loads(raw)
                fields = {str(k).lower(): v for k, v in data.items()}
                body = str(fields.pop("body", "") or fields.pop("text", "") or "")
            except json.JSONDecodeError as exc:
                _LOG.error("%s is not valid JSON: %s", path, exc)
        else:
            fields, body = _parse_post_txt(raw)

    images, videos = [], []
    for e in entries:
        ext = os.path.splitext(e)[1].lower()
        full = os.path.join(folder, e)
        if not os.path.isfile(full):
            continue
        if ext in IMAGE_EXT:
            images.append(full)
        elif ext in VIDEO_EXT:
            videos.append(full)

    if not (body or images or videos or fields.get("link") or fields.get("url")):
        _LOG.warning("Skipping %s - no text, media or link found", name)
        return None

    return Bundle(
        key=hashlib.sha1(name.encode("utf-8")).hexdigest()[:16],
        folder=folder,
        title=str(fields.get("title", "") or "").strip(),
        body=body,
        link=str(fields.get("link") or fields.get("url") or "").strip(),
        tags=_normalise_tags(fields.get("tags") or fields.get("hashtags")),
        targets=_split_list(fields.get("targets") or fields.get("platforms")),
        subreddits=[
            s.lstrip("/").removeprefix("r/")
            for s in _split_list(fields.get("subreddits") or fields.get("subreddit"))
        ],
        comment_template=str(
            fields.get("comment") or fields.get("first_comment") or ""
        ).strip(),
        flair=str(fields.get("flair", "") or "").strip(),
        nsfw=str(fields.get("nsfw", "")).strip().lower() in ("1", "true", "yes"),
        images=images,
        videos=videos,
    )


def scan(content_path):
    """Return every bundle under *content_path*, sorted by folder name."""
    if not os.path.isdir(content_path):
        _LOG.error("Content folder does not exist: %s", content_path)
        return []

    bundles = []
    for name in sorted(os.listdir(content_path)):
        folder = os.path.join(content_path, name)
        if not os.path.isdir(folder) or name.startswith((".", "_")):
            continue
        b = _read_bundle(folder)
        if b:
            bundles.append(b)

    _LOG.info("Loaded %d content bundle(s) from %s", len(bundles), content_path)
    return bundles
