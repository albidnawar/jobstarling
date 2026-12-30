r"""
Command-line run: searches every enabled website once (no portal), saves to the
database and updates Job_Matches.xlsx. Normally you use the portal instead:
    .venv\Scripts\python app.py
"""
import time

from jobfinder import runner


def main():
    runner.init()
    if not runner.start_scrape(trigger="command line"):
        raise SystemExit("A search is already running.")
    time.sleep(1)
    while runner.STATE["running"]:
        time.sleep(2)
    for line in runner.STATE["log"]:
        print(line)


if __name__ == "__main__":
    main()
