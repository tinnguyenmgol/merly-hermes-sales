import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import pytest
@pytest.fixture(autouse=True)
def _no_live_promotions(monkeypatch):
    # Promotion index reads Haravan in a background thread; tests opt in.
    monkeypatch.setenv('MERLY_PROMOTIONS_ENABLED','0')
