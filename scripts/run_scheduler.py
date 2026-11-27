"""Production runner for the knowledge-base update scheduler (Task 1).

    python scripts/run_scheduler.py                # runs forever, ticks every 30 s
    python scripts/run_scheduler.py --once         # single tick (for cron / CI)
    python scripts/run_scheduler.py --build-now    # force a build right away

Builds at kb_pipeline.schedule.update_time, retries after 15/30/60 minutes on
failure, activates only inside the maintenance window and rolls back
automatically if health checks fail within 5 minutes.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from supportbot.clock import SystemClock  # noqa: E402
from supportbot.config import get_settings  # noqa: E402
from supportbot.core.monitoring import Monitor  # noqa: E402
from supportbot.kb_pipeline.pipeline import KnowledgeBasePipeline  # noqa: E402
from supportbot.kb_pipeline.scheduler import UpdateScheduler  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--build-now", action="store_true")
    ap.add_argument("--interval", type=int, default=30)
    args = ap.parse_args()

    settings = get_settings()
    clock = SystemClock(settings.get("app.timezone"))
    monitor = Monitor(settings, settings.path("app.log_dir") / "metrics.jsonl")
    pipeline = KnowledgeBasePipeline(settings, clock, monitor=monitor)
    pipeline.bootstrap()
    sched = UpdateScheduler(pipeline, settings, clock, monitor)
    print(f"active version: {pipeline.active_version}; next build at {sched.state.next_run_at:%Y-%m-%d %H:%M}")
    if args.build_now:
        sched.run_update()
    while True:
        status = sched.tick()
        for row in sched.state.log:
            print(json.dumps(row))
        sched.state.log.clear()
        if args.once:
            print("status:", status)
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
