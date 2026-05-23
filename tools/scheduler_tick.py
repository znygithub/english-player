#!/usr/bin/env python3
"""Launchd tick: regenerate the rolling feed when the user is idle.

Runs every few minutes via `com.english-player.tick.plist`. Idempotent and
silent when nothing changes.
"""

from __future__ import annotations

import argparse
import sys

from rolling_feed import maybe_regenerate, regenerate_current_feed


def main() -> int:
    parser = argparse.ArgumentParser(description="Rolling feed scheduler tick")
    parser.add_argument("--pool", default="bcs-s04")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Skip cooldown check and regenerate now (used by manual triggers)",
    )
    args = parser.parse_args()

    if args.force:
        feed = regenerate_current_feed(args.pool)
        print(f"Force regenerated {feed.feed_id}: {len(feed.clips)} clips")
        return 0

    feed = maybe_regenerate(args.pool)
    if feed is None:
        return 0
    print(f"Regenerated {feed.feed_id}: {len(feed.clips)} clips")
    return 0


if __name__ == "__main__":
    sys.exit(main())
