"""The orchestrator.

Walks the content folder and publishes every bundle to every account that wants
it, then fires the automatic first comment and any cross-shares. Everything is
recorded in the state database, so stopping and restarting never double-posts.
"""

import dataclasses
import os
import random
import threading
import time

from . import content, log, platforms
from .state import State

_LOG = log.get("engine")


@dataclasses.dataclass
class Stats:
    posted: int = 0
    commented: int = 0
    shared: int = 0
    engaged: int = 0
    skipped: int = 0
    failed: int = 0
    planned: int = 0

    def line(self):
        return (
            f"posted {self.posted}, comments {self.commented}, "
            f"shares {self.shared}, engagements {self.engaged}, "
            f"skipped {self.skipped}, failed {self.failed}"
        )


class Engine:
    def __init__(self, cfg, state=None, stop_event=None, on_progress=None):
        self.cfg = cfg
        self.state = state or State(cfg.db_path)
        self.stop_event = stop_event or threading.Event()
        self.on_progress = on_progress or (lambda stats: None)
        self.stats = Stats()
        self._clients = {}

    # ------------------------------------------------------------------
    # client cache

    def client(self, account):
        if account.id not in self._clients:
            self._clients[account.id] = platforms.build(account, self.cfg)
        return self._clients[account.id]

    def close(self):
        for c in self._clients.values():
            c.close()
        self._clients.clear()

    # ------------------------------------------------------------------
    # helpers

    def _sleep(self, seconds, reason=""):
        """Sleep in small slices so Stop takes effect immediately."""
        if seconds <= 0:
            return True
        if reason:
            _LOG.info("Waiting %s before %s", _human(seconds), reason)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.stop_event.is_set():
                return False
            time.sleep(min(0.5, deadline - time.monotonic()))
        return True

    def _rate_blocked(self, account):
        """Return a reason string if this account should not post right now."""
        limits = account.limits
        if limits.per_day > 0:
            used = self.state.count_since(account.id, 24 * 3600)
            if used >= limits.per_day:
                return f"daily cap reached ({used}/{limits.per_day})"
        if limits.min_interval_seconds > 0:
            last = self.state.last_post_at(account.id)
            if last:
                wait = limits.min_interval_seconds - (time.time() - last)
                if wait > 0:
                    return f"min interval not elapsed ({_human(wait)} left)"
        return ""

    def _engage_blocked(self, account):
        """Engagement has its own budget - a like costs nothing like a post does."""
        eng = self.cfg.engagement
        if eng.per_day > 0:
            used = self.state.count_engagements_since(account.id, 24 * 3600)
            if used >= eng.per_day:
                return f"engagement cap reached ({used}/{eng.per_day})"
        if eng.min_interval_seconds > 0:
            last = self.state.last_engagement_at(account.id)
            if last:
                wait = eng.min_interval_seconds - (time.time() - last)
                if wait > 0:
                    return f"engagement interval not elapsed ({_human(wait)} left)"
        return ""

    def _record(self, bundle, account, kind, result, ref="", status=None):
        if status is None:
            status = "ok" if result.ok else ("skipped" if result.skipped else "failed")
        self.state.record(
            bundle_key=bundle.key,
            bundle_name=os.path.basename(bundle.folder.rstrip("\\/")),
            account_id=account.id,
            platform=account.platform,
            kind=kind,
            status=status,
            ref=ref,
            remote_id=result.remote_id,
            remote_url=result.url,
            error=result.error,
        )

    # ------------------------------------------------------------------
    # verification

    def verify_all(self):
        """Check every enabled account's credentials. Returns list of tuples."""
        out = []
        for account in self.cfg.enabled_accounts():
            if self.stop_event.is_set():
                break
            try:
                result = self.client(account).verify()
            except ValueError as exc:          # missing credentials
                result = type("R", (), {"ok": False, "error": str(exc), "url": ""})()
            except Exception as exc:
                result = type("R", (), {"ok": False,
                                        "error": f"{type(exc).__name__}: {exc}",
                                        "url": ""})()
            status = "OK" if result.ok else "FAIL"
            _LOG.info("[%s] %s (%s): %s %s", status, account.label, account.platform,
                      getattr(result, "url", ""), getattr(result, "error", ""))
            out.append((account, bool(result.ok), getattr(result, "error", "")))
        return out

    # ------------------------------------------------------------------
    # main loop

    def run(self, platform_filter=None, account_filter=None):
        cfg = self.cfg
        self.stats = Stats()

        bundles = content.scan(cfg.content_path)
        accounts = cfg.enabled_accounts(platform_filter)
        if account_filter:
            wanted = set(account_filter)
            accounts = [a for a in accounts if a.id in wanted]

        if not bundles:
            _LOG.error("No content bundles found in %s", cfg.content_path)
            return self.stats
        if not accounts:
            _LOG.error("No enabled accounts match the current selection")
            return self.stats

        self.stats.planned = self._count_pending(bundles, accounts)
        _LOG.info(
            "Starting run: %d bundle(s), %d account(s), %d item(s) still to post%s",
            len(bundles), len(accounts), self.stats.planned,
            " [DRY RUN]" if cfg.dry_run else "",
        )
        self.on_progress(self.stats)

        first_bundle = True
        for bundle in bundles:
            if self.stop_event.is_set():
                break

            targets = [a for a in accounts if bundle.wants(a)]
            if not targets:
                continue
            if not self._bundle_has_work(bundle, targets):
                _LOG.debug("Nothing left to do for %s", bundle.folder)
                continue

            # A dry run is a preview - never make the user sit through the
            # real posting intervals to see it.
            if not first_bundle and not cfg.dry_run:
                gap = random.randint(cfg.interval_min_seconds,
                                     cfg.interval_max_seconds)
                if not self._sleep(gap, "the next post"):
                    break
            first_bundle = False

            _LOG.info("--- %s ---", bundle.folder)
            self._do_bundle(bundle, targets)

            if cfg.max_posts_per_run and self.stats.posted >= cfg.max_posts_per_run:
                _LOG.info("Reached max_posts_per_run (%d), stopping",
                          cfg.max_posts_per_run)
                break

        _LOG.info("Run finished: %s", self.stats.line())
        self.on_progress(self.stats)
        return self.stats

    def _count_pending(self, bundles, accounts):
        n = 0
        for b in bundles:
            for a in accounts:
                if not b.wants(a):
                    continue
                try:
                    refs = self.client(a).refs(b)
                except Exception:
                    refs = [""]
                n += sum(1 for r in refs if not self.state.is_done(b.key, a.id, "post", r))
        return n

    def _bundle_has_work(self, bundle, targets):
        for a in targets:
            try:
                refs = self.client(a).refs(bundle)
            except Exception:
                refs = [""]
            for r in refs:
                if not self.state.is_done(bundle.key, a.id, "post", r):
                    return True
        return False

    def _do_bundle(self, bundle, targets):
        for i, account in enumerate(targets):
            if self.stop_event.is_set():
                return

            try:
                client = self.client(account)
            except Exception as exc:
                _LOG.error("[%s] cannot start client: %s", account.label, exc)
                self.stats.failed += 1
                self.on_progress(self.stats)
                continue

            try:
                refs = client.refs(bundle) or [""]
            except Exception as exc:
                _LOG.error("[%s] cannot resolve targets: %s", account.label, exc)
                refs = [""]

            for ref in refs:
                if self.stop_event.is_set():
                    return
                self._do_target(bundle, account, client, ref)

            if i < len(targets) - 1 and not self.cfg.dry_run:
                if not self._sleep(self.cfg.target_gap_seconds, "the next account"):
                    return

    def _do_target(self, bundle, account, client, ref):
        where = f"{account.label}" + (f" -> r/{ref}" if ref else "")

        if self.state.is_done(bundle.key, account.id, "post", ref):
            _LOG.debug("[%s] already posted, skipping", where)
            return

        blocked = self._rate_blocked(account)
        if blocked:
            _LOG.info("[%s] skipped: %s", where, blocked)
            self.stats.skipped += 1
            self.on_progress(self.stats)
            return

        if self.cfg.dry_run:
            preview = client.message_for(bundle).replace("\n", " ")[:120]
            _LOG.info("[DRY RUN] would post to %s: %s%s", where, preview,
                      f"  (+{len(client.images_for(bundle))} image(s))"
                      if client.images_for(bundle) else "")
            # Recorded as 'dry-run', never 'ok', so the real run still posts it.
            self._record(bundle, account, "post", _DryResult(), ref,
                         status="dry-run")
            self.stats.posted += 1
            self.on_progress(self.stats)
            # Keep going so the preview also covers comments and cross-shares.
            result = _DryResult(remote_id="DRYRUN", url="(dry run - no url)")
            self._auto_comment(bundle, account, client, result, ref, where)
            self._cross_share(bundle, account, result, where)
            self._auto_engage(bundle, account, result, where)
            return

        try:
            result = client.publish(bundle, ref)
        except Exception as exc:
            _LOG.exception("[%s] unexpected error while posting", where)
            result = _Failed(f"{type(exc).__name__}: {exc}")

        self._record(bundle, account, "post", result, ref)

        if result.skipped:
            _LOG.info("[%s] skipped: %s", where, result.error)
            self.stats.skipped += 1
            self.on_progress(self.stats)
            return
        if not result.ok:
            _LOG.error("[%s] FAILED: %s", where, result.error)
            self.stats.failed += 1
            self.on_progress(self.stats)
            return

        _LOG.info("[%s] posted: %s", where, result.url or result.remote_id)
        self.stats.posted += 1
        self.on_progress(self.stats)

        self._auto_comment(bundle, account, client, result, ref, where)
        self._cross_share(bundle, account, result, where)
        self._auto_engage(bundle, account, result, where)

    # ------------------------------------------------------------------

    def _auto_comment(self, bundle, account, client, post, ref, where):
        """Put the link and hashtags in the first comment on our own post."""
        template = bundle.comment_template or account.auto_comment
        text = bundle.fill(template)
        if not text:
            return
        if not client.supports_comment:
            return
        if self.state.is_done(bundle.key, account.id, "comment", ref):
            return

        if self.cfg.dry_run:
            _LOG.info("[DRY RUN]   -> first comment on %s: %s", where,
                      text.replace("\n", " ")[:110])
            self._record(bundle, account, "comment", _DryResult(), ref,
                         status="dry-run")
            self.stats.commented += 1
            self.on_progress(self.stats)
            return

        # Give the platform a moment to finish indexing the new post.
        if not self._sleep(random.uniform(4, 10)):
            return

        try:
            result = client.comment(post.remote_id, text)
        except Exception as exc:
            _LOG.exception("[%s] unexpected error while commenting", where)
            result = _Failed(f"{type(exc).__name__}: {exc}")

        self._record(bundle, account, "comment", result, ref)
        if result.ok:
            _LOG.info("[%s] first comment added", where)
            self.stats.commented += 1
        elif result.skipped:
            _LOG.debug("[%s] comment skipped: %s", where, result.error)
        else:
            _LOG.warning("[%s] comment failed: %s", where, result.error)
        self.on_progress(self.stats)

    def _cross_share(self, bundle, source_account, post, where):
        """Re-share our own new post from the accounts listed in share_to."""
        for target_id in source_account.share_to:
            if self.stop_event.is_set():
                return
            target = self.cfg.account(target_id)
            if target is None:
                _LOG.warning("[%s] share_to references unknown account %r",
                             where, target_id)
                continue
            if not target.enabled:
                continue

            ref = f"from:{source_account.id}"
            if self.state.is_done(bundle.key, target.id, "share", ref):
                continue

            try:
                sharer = self.client(target)
            except Exception as exc:
                _LOG.error("[share] cannot start client for %s: %s", target.label, exc)
                continue

            if self.cfg.dry_run:
                how = ("native repost" if target.platform == source_account.platform
                       else "link post back to the original")
                _LOG.info("[DRY RUN]   -> share %s to %s (%s)",
                          source_account.label, target.label, how)
                self._record(bundle, target, "share", _DryResult(), ref,
                             status="dry-run")
                self.stats.shared += 1
                self.on_progress(self.stats)
                continue

            if not self._sleep(random.uniform(5, 15)):
                return

            try:
                if target.platform == source_account.platform:
                    # Native repost / retweet / reblog / crosspost.
                    result = sharer.share(post.remote_id, post.url, bundle)
                else:
                    # Across platforms there is no native share, so publish a
                    # post that links back to the original.
                    linked = dataclasses.replace(
                        bundle, link=post.url or bundle.link
                    )
                    result = sharer.publish(linked, "")
            except Exception as exc:
                _LOG.exception("[share] unexpected error sharing to %s", target.label)
                result = _Failed(f"{type(exc).__name__}: {exc}")

            self._record(bundle, target, "share", result, ref)
            if result.ok:
                _LOG.info("[share] %s -> %s: %s", source_account.label,
                          target.label, result.url or result.remote_id)
                self.stats.shared += 1
            elif result.skipped:
                _LOG.debug("[share] %s skipped: %s", target.label, result.error)
            else:
                _LOG.warning("[share] %s failed: %s", target.label, result.error)
            self.on_progress(self.stats)

    def _auto_engage(self, bundle, source_account, post, where):
        """Like / repost our own new post from the other accounts we own.

        Only accounts listed on the poster act, only on the same platform (there
        is no way to like an X post from Tumblr), and never on anyone else's
        content - third-party engagement goes through the Approvals queue.
        """
        eng = self.cfg.engagement
        if not (eng.enabled and eng.own_accounts):
            return
        if not post.remote_id:
            return

        # share_to already performs the native repost in _cross_share; doing it
        # again here would post the same thing twice.
        already_reposted = set(source_account.share_to)
        partners = source_account.engage_with or source_account.share_to

        for target_id in partners:
            if self.stop_event.is_set():
                return
            target = self.cfg.account(target_id)
            if target is None:
                _LOG.warning("[%s] engage_with references unknown account %r",
                             where, target_id)
                continue
            if not target.enabled or target.id == source_account.id:
                continue
            if target.platform != source_account.platform:
                continue                      # cross-platform liking is not a thing

            try:
                client = self.client(target)
            except Exception as exc:
                _LOG.error("[engage] cannot start client for %s: %s", target.label, exc)
                continue

            for action in eng.actions:
                if self.stop_event.is_set():
                    return
                if not client.can(action):
                    continue
                if action == "repost" and target_id in already_reposted:
                    continue
                if self.state.engaged(target.id, action, post.remote_id):
                    continue

                if self.cfg.dry_run:
                    _LOG.info("[DRY RUN]   -> %s %s's post from %s",
                              action, source_account.label, target.label)
                    self.state.record_engagement(
                        target.id, target.platform, action, post.remote_id,
                        _DryResult(), status="dry-run")
                    self.stats.engaged += 1
                    self.on_progress(self.stats)
                    continue

                blocked = self._engage_blocked(target)
                if blocked:
                    _LOG.info("[engage] %s skipped: %s", target.label, blocked)
                    self.stats.skipped += 1
                    self.on_progress(self.stats)
                    break                     # the rest of this account is capped too

                if not self._sleep(random.uniform(3, 9)):
                    return

                try:
                    result = getattr(client, action)(post.remote_id)
                except Exception as exc:
                    _LOG.exception("[engage] unexpected error on %s", target.label)
                    result = _Failed(f"{type(exc).__name__}: {exc}")

                self.state.record_engagement(target.id, target.platform, action,
                                             post.remote_id, result)
                if result.ok:
                    _LOG.info("[engage] %s %sd %s's post", target.label, action,
                              source_account.label)
                    self.stats.engaged += 1
                elif result.skipped:
                    _LOG.debug("[engage] %s %s skipped: %s", target.label, action,
                               result.error)
                else:
                    _LOG.warning("[engage] %s %s failed: %s", target.label, action,
                                 result.error)
                self.on_progress(self.stats)

    # ------------------------------------------------------------------
    # approved actions

    def send_approved_actions(self):
        """Carry out the queue rows a human ticked off - reply, like, repost,
        follow.

        Nothing here fires automatically. A row only reaches 'approved' when
        someone pressed Approve in the GUI, which is what keeps third-party
        engagement deliberate rather than a firehose.
        """
        sent = failed = 0
        for row in self.state.approved_replies():
            if self.stop_event.is_set():
                break
            account = self.cfg.account(row["account_id"])
            if account is None or not account.enabled:
                self.state.set_reply_status(row["id"], "failed",
                                            "account missing or disabled")
                failed += 1
                continue
            action = row.get("action") or "reply"
            try:
                client = self.client(account)
                if self.cfg.dry_run:
                    # Leave the row approved so the real run still sends it.
                    _LOG.info("[DRY RUN] would %s on %s%s", action,
                              row["target_url"] or row["target_id"],
                              ": " + row["draft"][:120] if action == "reply" else "")
                    sent += 1
                    continue
                if action == "reply":
                    result = client.comment(row["target_id"], row["draft"])
                elif action in ("like", "repost", "follow"):
                    result = getattr(client, action)(row["target_id"])
                else:
                    result = _Failed(f"unknown queued action {action!r}")
            except Exception as exc:
                result = _Failed(f"{type(exc).__name__}: {exc}")

            if result.ok:
                self.state.set_reply_status(row["id"], "sent")
                _LOG.info("%s on %s", action.capitalize(),
                          row["target_url"] or row["target_id"])
                sent += 1
            else:
                self.state.set_reply_status(row["id"], "failed", result.error)
                _LOG.warning("%s failed on %s: %s", action.capitalize(),
                             row["target_id"], result.error)
                failed += 1

            # A like costs far less goodwill than a reply, so it does not need
            # the same long, human-looking pause between rows.
            gap = random.uniform(30, 90) if action == "reply" else random.uniform(5, 20)
            if not self._sleep(gap):
                break

        _LOG.info("Approved actions: %d sent, %d failed", sent, failed)
        return sent, failed

    # Kept so older callers and scripts keep working.
    send_approved_replies = send_approved_actions


# ----------------------------------------------------------------------


@dataclasses.dataclass
class _DryResult:
    ok: bool = True
    remote_id: str = ""
    url: str = ""
    error: str = ""
    skipped: bool = False


@dataclasses.dataclass
class _Failed:
    error: str
    ok: bool = False
    remote_id: str = ""
    url: str = ""
    skipped: bool = False


def _human(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    return f"{seconds // 3600}h {(seconds % 3600) // 60}m"
