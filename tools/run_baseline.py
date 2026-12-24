"""Run isolated pytest; optionally bound selector waits on restricted hosts.

Usage: .venv/bin/python tools/run_baseline.py --poll-selector -q
The workaround retains real threads and async execution. It only bounds idle
selector waits when cross-thread wakeups fail in the host sandbox.
"""
from __future__ import annotations

import asyncio
import selectors
import sys
from pathlib import Path


def main() -> int:
    args = sys.argv[1:]
    if "--poll-selector" in args:
        args.remove("--poll-selector")

        class PollSelector(selectors.DefaultSelector):
            def select(self, timeout=None):
                return super().select(0.05 if timeout is None else min(timeout, 0.05))

        class Policy(asyncio.DefaultEventLoopPolicy):
            def new_event_loop(self):
                return asyncio.SelectorEventLoop(PollSelector())

        asyncio.set_event_loop_policy(Policy())
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import pytest

    return pytest.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
