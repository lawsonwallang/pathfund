# Lets tests import project code (e.g. "from scraper import academicworks")
# when pytest is run from the project folder.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
