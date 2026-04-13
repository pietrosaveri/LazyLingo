"""
Daily Duolingo Scheduler
------------------------
Runs the agent automatically every day at the configured time.

Usage:
    python scheduler.py           # Start the scheduler (runs indefinitely)
    python scheduler.py --now     # Run once immediately (for testing)
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

import schedule

AGENT_SCRIPT = Path(__file__).parent / "agent.py"
RUN_AT = "08:00"  # 24h time — change to your preferred daily time


def run_agent(skill: str | None = None) -> None:
    print(f"\n[scheduler] Starting Duolingo session...")
    cmd = [sys.executable, str(AGENT_SCRIPT)]
    if skill:
        cmd += ["--skill", skill]
    result = subprocess.run(cmd, cwd=str(AGENT_SCRIPT.parent))
    if result.returncode == 0:
        print("[scheduler] Session completed successfully.")
    else:
        print(f"[scheduler] Session ended with exit code {result.returncode}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Daily Duolingo Scheduler")
    parser.add_argument("--now", action="store_true", help="Run once immediately")
    parser.add_argument(
        "--skill",
        default=None,
        metavar="NAME",
        help="Language skill to pass to agent.py (e.g. spanish, french)",
    )
    args = parser.parse_args()

    if args.now:
        run_agent(skill=args.skill)
    else:
        print(f"[scheduler] Duolingo bot will run daily at {RUN_AT}")
        print(f"[scheduler] Skill    : {args.skill or 'none'}")
        print(f"[scheduler] Use --now to trigger immediately for testing\n")
        schedule.every().day.at(RUN_AT).do(run_agent, skill=args.skill)
        while True:
            schedule.run_pending()
            time.sleep(30)
