"""
Daily Duolingo Scheduler
------------------------
Runs the agent automatically every day at the configured time.

Usage:
    python scheduler.py           # Start the scheduler (runs indefinitely)
    python scheduler.py --now     # Run once immediately (for testing)
"""

import subprocess
import sys
import time
from pathlib import Path

import schedule
import notifier

AGENT_SCRIPT = Path(__file__).parent / "agent.py"
RUN_AT = "08:00"  # 24h time — change to your preferred daily time


def run_agent() -> None:
    print(f"\n[scheduler] Starting Duolingo session...")
    result = subprocess.run(
        [sys.executable, str(AGENT_SCRIPT)],
        cwd=str(AGENT_SCRIPT.parent),
    )
    if result.returncode == 0:
        print("[scheduler] Session completed successfully.")
    else:
        print(f"[scheduler] Session ended with exit code {result.returncode}.")
        notifier.notify("crash", f"Scheduler: agent process exited with code {result.returncode}.")


if __name__ == "__main__":
    if "--now" in sys.argv:
        run_agent()
    else:
        print(f"[scheduler] Duolingo bot will run daily at {RUN_AT}")
        print(f"[scheduler] Use --now to trigger immediately for testing\n")
        schedule.every().day.at(RUN_AT).do(run_agent)
        while True:
            schedule.run_pending()
            time.sleep(30)
