import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from finops.pricing import PriceSheet  # noqa: E402
from finops.runner import Runner  # noqa: E402
from finops.simulate import SimulatedClient  # noqa: E402
from finops.workload import Workload  # noqa: E402

WORKLOAD_DIR = ROOT / "workloads" / "azd-foundry-search-agent"
PRICES = ROOT / "prices" / "azure-eastus2.json"
PERFECT = {"gpt-5": 0.0, "gpt-5-mini": 0.0, "gpt-6-luna": 0.0}


def workload():
    return Workload.load(WORKLOAD_DIR)


def prices():
    return PriceSheet.load(PRICES)


def simulated_run(out, error_rates=PERFECT, cases=None, trials=1, mode=None, **kwargs):
    wl = workload()
    runner = Runner(wl, SimulatedClient(wl, error_rates=error_rates), prices(), out,
                    trials=trials, workers=1, max_cost_usd=1000, **kwargs)
    run_dir = runner.run(cases=cases)
    if mode:  # tests only: pretend, to exercise the paths that require a measured run
        manifest = json.loads((run_dir / "manifest.json").read_text())
        manifest["mode"] = mode
        (run_dir / "manifest.json").write_text(json.dumps(manifest))
    return run_dir
