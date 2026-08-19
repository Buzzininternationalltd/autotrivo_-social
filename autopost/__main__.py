"""Command line interface: python -m autopost <command>

Commands:
    gui       open the dashboard (same as run_gui.py)
    scan      list the content bundles that would be posted
    verify    check every account's credentials
    run       post everything that has not been posted yet
    replies   send replies that were approved in the GUI
    history   print recent activity

Useful flags:
    --dry-run / --live      override config.json for this run
    --only fb_page,x_main   restrict to specific account ids
    --platform facebook,x   restrict to specific platforms
    --root PATH             project folder (defaults to this file's parent)
"""

import argparse
import os
import sys

from . import config, content, log
from .engine import Engine
from .state import State

DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _split(value):
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def build_parser():
    p = argparse.ArgumentParser(prog="autopost", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command",
                   choices=["gui", "scan", "verify", "run", "replies", "history"])
    p.add_argument("--root", default=DEFAULT_ROOT)
    p.add_argument("--only", default="", help="comma separated account ids")
    p.add_argument("--platform", default="", help="comma separated platforms")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--live", action="store_true",
                   help="actually post, overriding dry_run in config.json")
    p.add_argument("--limit", type=int, default=0,
                   help="stop after N successful posts")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    root = os.path.abspath(args.root)

    if args.command == "gui":
        from .gui import main as gui_main
        gui_main(root)
        return 0

    log.setup(os.path.join(root, "logs"))
    cfg = config.load(root)

    if args.dry_run:
        cfg.dry_run = True
    if args.live:
        cfg.dry_run = False
    if args.limit:
        cfg.max_posts_per_run = args.limit

    if args.command == "scan":
        bundles = content.scan(cfg.content_path)
        for b in bundles:
            bits = [os.path.basename(b.folder)]
            if b.title:
                bits.append(f"title={b.title[:40]!r}")
            if b.images:
                bits.append(f"{len(b.images)} image(s)")
            if b.videos:
                bits.append(f"{len(b.videos)} video(s)")
            if b.link:
                bits.append(f"link={b.link}")
            if b.tags:
                bits.append(" ".join(b.tags))
            if b.subreddits:
                bits.append("r/" + " r/".join(b.subreddits))
            if b.targets:
                bits.append(f"targets={','.join(b.targets)}")
            print("  " + "  |  ".join(bits))
        print(f"\n{len(bundles)} bundle(s) in {cfg.content_path}")
        return 0

    if args.command == "history":
        state = State(cfg.db_path)
        import datetime
        for r in reversed(state.history(100)):
            when = datetime.datetime.fromtimestamp(r["created_at"]).strftime(
                "%Y-%m-%d %H:%M")
            print(f"{when}  {r['status']:<8} {r['kind']:<8} {r['account_id']:<18}"
                  f"{r['bundle_name']:<20} {r['remote_url'] or r['error'][:80]}")
        state.close()
        return 0

    engine = Engine(cfg, State(cfg.db_path))
    try:
        if args.command == "verify":
            results = engine.verify_all()
            bad = [a.label for a, ok, _ in results if not ok]
            if bad:
                print(f"\nFAILED: {', '.join(bad)}")
                return 1
            print(f"\nAll {len(results)} account(s) OK")
            return 0

        if args.command == "replies":
            engine.send_approved_replies()
            return 0

        stats = engine.run(
            platform_filter=_split(args.platform) or None,
            account_filter=_split(args.only) or None,
        )
        print("\n" + stats.line())
        return 1 if stats.failed else 0
    except KeyboardInterrupt:
        engine.stop_event.set()
        print("\nStopped.")
        return 130
    finally:
        engine.close()


if __name__ == "__main__":
    sys.exit(main())
