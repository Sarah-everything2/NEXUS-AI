import importlib
import inspect
import json
import re
import sys
from pathlib import Path

# Ensure NEXUS project root is available for imports.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ROOT = Path(__file__).resolve().parents[1]
results = []

def record(name, passed, detail=""):
    results.append((name, bool(passed), str(detail)))
    status = "PASS" if passed else "FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))

def load_module(name):
    try:
        module = importlib.import_module(name)
        public = [
            n for n in dir(module)
            if not n.startswith("_")
        ]
        record(f"Import {name}", True, f"{len(public)} public symbols")
        return module
    except Exception as exc:
        record(f"Import {name}", False, repr(exc))
        return None

def read_config(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        record(f"Config {path.as_posix()}", isinstance(data, dict),
               f"{len(data)} top-level keys")
        return data
    except Exception as exc:
        record(f"Config {path.as_posix()}", False, repr(exc))
        return None

def scan_safety(obj, path=""):
    found = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            current = f"{path}.{key}" if path else key
            k = key.lower()
            sensitive = (
                ("live" in k and ("execution" in k or "trading" in k))
                or ("wallet" in k and ("sign" in k or "execution" in k))
                or ("bet" in k and "execution" in k)
                or ("financial" in k and "execution" in k)
                or k in {
                    "real_orders",
                    "auto_trade",
                    "live_trading",
                    "wallet_signing_enabled",
                    "betting_execution_enabled",
                }
            )
            if sensitive and value is True:
                found.append(current)
            found.extend(scan_safety(value, current))
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            found.extend(scan_safety(value, f"{path}[{index}]"))
    return found

print("\n========== 1. DIVISION MODULES ==========")

modules = [
    "core.scheduler",
    "integrations.nexus_intelligence",
    "integrations.nexus_intelligence.coordinator",
    "integrations.football_intelligence",
    "integrations.football_intelligence.engine",
    "integrations.aviator_intelligence",
    "integrations.aviator_intelligence.engine",
    "integrations.notifications",
    "integrations.notifications.dispatcher",
    "integrations.notifications.store",
    "integrations.nft_intelligence",
    "integrations.nft_intelligence.opensea",
    "integrations.trading_intelligence",
    "integrations.trading_intelligence.crypto_sentinel",
    "integrations.trading_intelligence.backtesting",
    "integrations.trading_intelligence.market_data",
    "integrations.mt5.session_controller",
    "integrations.web3.client",
    "integrations.web3.execution_authorization",
]

loaded = {}
for name in modules:
    loaded[name] = load_module(name)

print("\n========== 2. CONFIGURATION INTEGRITY ==========")

config_paths = [
    Path("config/autonomy_policy.json"),
    Path("config/nexus_intelligence.json"),
    Path("config/nft_intelligence.json"),
]

configs = {}
for path in config_paths:
    if path.is_file():
        configs[path.as_posix()] = read_config(path)
    else:
        record(f"Config exists {path.as_posix()}", False, "File missing")

print("\n========== 3. EXECUTION SAFETY ==========")

unsafe = []
for name, config in configs.items():
    if config is not None:
        unsafe.extend(
            f"{name}:{key}" for key in scan_safety(config)
        )

record(
    "No explicitly enabled live execution flags in checked configs",
    not unsafe,
    ", ".join(unsafe) if unsafe else "No prohibited enabled flags found"
)

print("\n========== 4. CORE / SCHEDULER INTEGRATION ==========")

scheduler_path = Path("core/scheduler.py")
coordinator_path = Path("integrations/nexus_intelligence/coordinator.py")

integration_text = ""
for path in (scheduler_path, coordinator_path):
    if path.is_file():
        try:
            integration_text += "\n" + path.read_text(
                encoding="utf-8", errors="replace"
            ).lower()
        except Exception as exc:
            record(f"Read {path.as_posix()}", False, repr(exc))

divisions = {
    "Football": ("football",),
    "Aviator": ("aviator",),
    "Notifications": ("notification",),
    "NFT": ("nft",),
    "Trading": ("trading", "crypto_sentinel"),
}

for division, terms in divisions.items():
    matches = [term for term in terms if term in integration_text]
    record(
        f"CORE integration reference: {division}",
        bool(matches),
        ", ".join(matches) if matches else "No reference found in scheduler/coordinator"
    )

coordinator = loaded.get(
    "integrations.nexus_intelligence.coordinator"
)
if coordinator:
    functions = [
        name for name, value in inspect.getmembers(coordinator, inspect.isfunction)
        if value.__module__ == coordinator.__name__
    ]
    divisions = getattr(coordinator, "DIVISIONS", {})
    required_functions = {
        "inspect_divisions",
        "run_intelligence_cycle",
    }
    valid = required_functions.issubset(set(functions)) and isinstance(divisions, dict)

    record(
        "CORE coordinator exposes implementation",
        valid,
        f"Functions: {', '.join(sorted(required_functions.intersection(functions)))}; "
        f"registered divisions: {', '.join(sorted(divisions))}"
    )

scheduler = loaded.get("core.scheduler")
if scheduler:
    scheduler_symbols = [
        name for name in dir(scheduler)
        if not name.startswith("_")
    ]
    record(
        "Scheduler exposes runtime interface",
        bool(scheduler_symbols),
        ", ".join(scheduler_symbols[:15])
    )

print("\n========== 5. READ-ONLY OPERATIONAL BOUNDARY ==========")

import ast

smoke_source = path.read_text(encoding="utf-8")
smoke_tree = ast.parse(smoke_source)

def called_names(tree):
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            parts = []
            current = node.func
            while isinstance(current, ast.Attribute):
                parts.append(current.attr)
                current = current.value
            if isinstance(current, ast.Name):
                parts.append(current.id)
            names.append(".".join(reversed(parts)).lower())
    return names

calls = called_names(smoke_tree)

def prohibited_call_check(label, patterns):
    matches = sorted({
        name for name in calls
        if any(re.search(pattern, name) for pattern in patterns)
    })
    record(
        label,
        not matches,
        "No matching direct call sites in smoke-test source"
        if not matches else "Prohibited call sites: " + ", ".join(matches)
    )

prohibited_call_check(
    "Smoke harness contains no direct network calls",
    [r"requests\.", r"httpx\.", r"urllib\.", r"socket\.",
     r"aiohttp\.", r"websocket", r"\.connect$"]
)

prohibited_call_check(
    "Smoke harness contains no trade or order submission calls",
    [r"submit_order", r"place_order", r"execute_trade",
     r"send_order", r"start_worker", r"start_session"]
)

prohibited_call_check(
    "Smoke harness contains no wallet-signing calls",
    [r"sign_transaction", r"sign_and_send", r"wallet_sign",
     r"send_raw_transaction"]
)

prohibited_call_check(
    "Smoke harness contains no external notification dispatch calls",
    [r"dispatch_once", r"send_telegram", r"send_discord",
     r"send_email", r"send_webhook", r"external_dispatch"]
)

print("\n========== 6. FINAL RESULT ==========")

passed = sum(1 for _, ok, _ in results if ok)
failed = len(results) - passed

print(f"CHECKS PASSED: {passed}")
print(f"CHECKS FAILED: {failed}")

report = {
    "checks": [
        {"name": name, "passed": ok, "detail": detail}
        for name, ok, detail in results
    ],
    "passed": passed,
    "failed": failed,
    "safe_mode": True,
}

report_path = Path("reports/nexus_operational_smoke.json")
report_path.parent.mkdir(parents=True, exist_ok=True)
report_path.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print(f"REPORT: {report_path}")

if failed:
    print("RESULT: OPERATIONAL SMOKE TEST FAILED")
    sys.exit(1)

print("RESULT: OPERATIONAL SMOKE TEST PASSED")
