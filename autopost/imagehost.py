"""Turn a local image path into a public HTTPS URL.

The Threads API will not accept a file upload - it only takes a public URL and
fetches the image itself. Facebook, X, Tumblr and Reddit all accept real file
uploads, so this is only needed for Threads (and optionally Tumblr).

Providers:
    base_url  - you already publish the images on your own site; the local file
                name is appended to the configured base URL. Zero third parties.
    catbox    - anonymous upload to catbox.moe
    imgur     - anonymous upload to imgur (needs a free client id)
    none      - refuse, so Threads image posts are skipped rather than failing
"""

import os

import requests

from . import log

_LOG = log.get("imagehost")
_CACHE = {}
_TIMEOUT = 120


class HostError(RuntimeError):
    pass


def _via_base_url(path, host):
    if not host.base_url:
        raise HostError("image_host.provider is 'base_url' but base_url is empty")
    return f"{host.base_url}/{os.path.basename(path)}"


def _via_catbox(path, host):
    with open(path, "rb") as fh:
        resp = requests.post(
            "https://catbox.moe/user/api.php",
            data={"reqtype": "fileupload"},
            files={"fileToUpload": (os.path.basename(path), fh)},
            timeout=_TIMEOUT,
        )
    resp.raise_for_status()
    url = resp.text.strip()
    if not url.startswith("http"):
        raise HostError(f"catbox returned an unexpected response: {url[:200]}")
    return url


def _via_imgur(path, host):
    if not host.imgur_client_id:
        raise HostError("image_host.provider is 'imgur' but imgur_client_id is empty")
    with open(path, "rb") as fh:
        resp = requests.post(
            "https://api.imgur.com/3/image",
            headers={"Authorization": f"Client-ID {host.imgur_client_id}"},
            files={"image": fh},
            timeout=_TIMEOUT,
        )
    if resp.status_code >= 400:
        raise HostError(f"imgur upload failed ({resp.status_code}): {resp.text[:200]}")
    return resp.json()["data"]["link"]


_PROVIDERS = {
    "base_url": _via_base_url,
    "catbox": _via_catbox,
    "imgur": _via_imgur,
}


def public_url(path, host):
    """Return a public URL for the local file *path*.

    Results are cached for the life of the process so a bundle posted to several
    accounts only uploads once.
    """
    if path.lower().startswith(("http://", "https://")):
        return path

    cache_key = (host.provider, os.path.abspath(path))
    if cache_key in _CACHE:
        return _CACHE[cache_key]

    fn = _PROVIDERS.get(host.provider)
    if fn is None:
        raise HostError(
            "No image host configured. Set image_host.provider in config.json to "
            "'base_url', 'catbox' or 'imgur' to enable image posts on Threads."
        )

    url = fn(path, host)
    _LOG.info("Hosted %s -> %s", os.path.basename(path), url)
    _CACHE[cache_key] = url
    return url
