#!/usr/bin/env python3
"""Launchd tick: ensure today's feed exists. Idempotent.

In the new daily-feed model there is no automatic background regeneration —
the feed is generated lazily on first dashboard hit and never expires within
a day. This script is kept so launchd plists still resolve, but it's now a
thin no-op (or `--force` regeneration on demand).
"""

from __future__ import annotations

import argparse
import sys

from daily_feed import ensure_today_feed, regenerate_today_feed


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily feed scheduler tick")
    parser.add_argument("--pool", default="bcs-s04")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate today's feed even if it exists",
    )
    args = parser.parse_args()

    if args.force:
        feed = regenerate_today_feed(args.pool)
        print(f"Force regenerated {feed.feed_id}: {len(feed.clips)} clips")
        return 0

    feed = ensure_today_feed(args.pool)
    print(f"Ensured {feed.feed_id}: {len(feed.clips)} clips")
    return 0


if __name__ == "__main__":
    sys.exit(main())
