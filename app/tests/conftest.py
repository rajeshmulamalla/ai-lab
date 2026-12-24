import os
import sys

# Make `from main import app` work when pytest is run from the app/ directory.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
