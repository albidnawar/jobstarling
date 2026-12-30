"""Job Finder portal package."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "jobfinder.db"
CONFIG_PATH = ROOT / "config.json"
CV_DIR = ROOT / "cv"
EXCEL_PATH = ROOT / "Job_Matches.xlsx"
