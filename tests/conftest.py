import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import pytest
@pytest.fixture(autouse=True)
def _no_live_promotions(monkeypatch):
    # Promotion index reads Haravan in a background thread; tests opt in.
    monkeypatch.setenv('MERLY_PROMOTIONS_ENABLED','0')

@pytest.fixture(autouse=True)
def _empty_ai_line():
    # The AI waiting line lives in process memory; no test inherits another's.
    import fast_limits
    fast_limits._WAITING.clear();yield;fast_limits._WAITING.clear()
