from __future__ import annotations

import argparse
import time

from integrations.notifications.dispatcher import dispatch_once


def main() -> None:
    parser = argparse.ArgumentParser(description="NEXUS notification worker")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=10)
    args = parser.parse_args()

    if isinstance(args.interval, bool) or not 2 <= args.interval <= 300:
        parser.error("--interval must be between 2 and 300 seconds")

    if args.once:
        print(dispatch_once())
        return

    print("NEXUS notification worker started. Press Ctrl+C to stop.")
    try:
        while True:
            result = dispatch_once()
            if result["claimed"]:
                print(result)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("NEXUS notification worker stopped.")


if __name__ == "__main__":
    main()
