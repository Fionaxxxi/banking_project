"""Isolated entry point. Example: python deploy/upgrade_acceptance.py --stage M0."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
if '--stage' in sys.argv and sys.argv[sys.argv.index('--stage')+1:][:1] == ['M6']:
    from upgrade.m6_runner import main
elif '--stage' in sys.argv and sys.argv[sys.argv.index('--stage')+1:][:1] == ['M5']:
    from upgrade.m5_runner import main
elif '--stage' in sys.argv and sys.argv[sys.argv.index('--stage')+1:][:1] == ['M4']:
    from upgrade.m4_runner import main
elif '--stage' in sys.argv and sys.argv[sys.argv.index('--stage')+1:][:1] == ['M3']:
    from upgrade.m3_runner import main
elif '--stage' in sys.argv and sys.argv[sys.argv.index('--stage')+1:][:1] == ['M2']:
    from upgrade.m2_runner import main
elif '--stage' in sys.argv and sys.argv[sys.argv.index('--stage')+1:][:1] == ['M1']:
    from upgrade.m1_runner import main
else:
    from upgrade.runner import main

if __name__ == "__main__":
    raise SystemExit(main())
