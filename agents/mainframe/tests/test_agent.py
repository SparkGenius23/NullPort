import sys
import types
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.modules.setdefault("requests", types.SimpleNamespace())

from agent import rakf_activation_failed


def test_rakf_activation_ignores_old_failure_when_latest_run_succeeds():
    hercules_log = """
20.49.19 STC   38  $HASP100 RAKFUSER ON STCINRDR
20.49.19 STC   38  $HASP373 RAKFUSER STARTED
20.49.19 STC   38  IEF403I RAKFUSER - STARTED - TIME=20.49.19
20.49.19 STC   38  RAKFUIDS2  INPUT DATA INVALID OR OUT OF SEQ.
20.49.19 STC   38  ZZZ1008  PAYROLL  ******** N
20.49.19 STC   38  RAKFUIDSX  ** PROGRAM TERMINATED **
20.49.19 STC   38  $HASP250 RAKFUSER IS PURGED
20.54.49 STC   39  $HASP100 RAKFUSER ON STCINRDR
20.54.49 STC   39  $HASP373 RAKFUSER STARTED
20.54.49 STC   39  IEF403I RAKFUSER - STARTED - TIME=20.54.49
20.54.49 STC   39  RAKFUIDS4  USER TABLE UPDATED
20.54.49 STC   39  $HASP250 RAKFUSER IS PURGED
"""

    assert rakf_activation_failed(hercules_log) is False


def test_rakf_activation_detects_latest_failure():
    hercules_log = """
20.54.49 STC   39  $HASP100 RAKFUSER ON STCINRDR
20.54.49 STC   39  RAKFUIDS4  USER TABLE UPDATED
20.54.49 STC   39  $HASP250 RAKFUSER IS PURGED
20.55.19 STC   40  $HASP100 RAKFUSER ON STCINRDR
20.55.19 STC   40  IEF403I RAKFUSER - STARTED - TIME=20.55.19
20.55.19 STC   40  RAKFUIDS2  INPUT DATA INVALID OR OUT OF SEQ.
20.55.19 STC   40  RAKFUIDSX  ** PROGRAM TERMINATED **
20.55.19 STC   40  $HASP250 RAKFUSER IS PURGED
"""

    assert rakf_activation_failed(hercules_log) is True
