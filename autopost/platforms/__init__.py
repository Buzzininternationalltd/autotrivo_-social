"""Platform clients. Import :func:`build` to get a client for an account."""

from .base import Platform, Result, TransientError

_REGISTRY = {}


def build(account, cfg):
    """Return a ready client for *account*, or raise ValueError."""
    if not _REGISTRY:
        _load()
    cls = _REGISTRY.get(account.platform)
    if cls is None:
        raise ValueError(f"No client implemented for platform {account.platform!r}")
    return cls(account, cfg)


def available():
    if not _REGISTRY:
        _load()
    return sorted(_REGISTRY)


def _load():
    from .facebook import FacebookPage
    from .threads import Threads
    from .x import X
    from .tumblr import Tumblr
    from .reddit import Reddit

    for cls in (FacebookPage, Threads, X, Tumblr, Reddit):
        _REGISTRY[cls.name] = cls


__all__ = ["Platform", "Result", "TransientError", "build", "available"]
