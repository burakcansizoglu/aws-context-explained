"""Offline monthly AWS Context estimates. See README.md for scope and exclusions."""
import argparse
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path


DEFAULTS = Path(__file__).with_name("assumptions.json")
OPERATIONS = ("answers", "searches", "traversals")


def number(value, field, *, count=False):
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a number")
    try:
        value = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a number") from exc
    if not value.is_finite() or value < 0:
        raise ValueError(f"{field} must be finite and nonnegative")
    if count and value != value.to_integral_value():
        raise ValueError(f"{field} must be a whole number")
    return value


def estimate(config, workload, trial_units=0):
    """Apply one remaining allowance to one workload. Keep full precision until display."""
    trial = number(trial_units, "trial units")
    if trial > number(config["trial_limit_units"], "trial limit"):
        raise ValueError("trial units exceed the one-time allowance")
    required = {*OPERATIONS, "other_units", "billable_graph_gb_month"}
    if set(workload) != required:
        raise ValueError(f"check scenario fields {sorted(set(workload) ^ required)}")
    units = number(workload["other_units"], "other units")
    for operation in OPERATIONS:
        sample = config["sample_work"][operation]
        calls = number(workload[operation], operation, count=True)
        volume = number(sample["calls"], f"{operation} sample calls", count=True)
        if not volume:
            raise ValueError(f"{operation} sample calls must be positive")
        units += calls * number(sample["units"], f"{operation} sample units") / volume
    paid = max(Decimal(0), units - trial)
    work = paid * number(config["usd_per_agent_unit"], "unit rate")
    storage = number(workload["billable_graph_gb_month"], "billable GB-month") * number(
        config["usd_per_billable_graph_gb_month"], "storage rate"
    )
    return units, paid, work, storage, work + storage


def usd(amount, places=2):
    return format(amount.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), "f")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", help="one scenario key, defaults to all")
    parser.add_argument("--config", type=Path, default=DEFAULTS, help="editable JSON file")
    parser.add_argument("--trial-units", default="0", help="unused units still valid in this window")
    parser.add_argument("--accepted", type=int, help="verified useful results in this window")
    args = parser.parse_args()
    try:
        trial = number(args.trial_units, "trial units")
        if (trial or args.accepted is not None) and not args.scenario:
            parser.error("select one scenario to apply a trial or count accepted results")
        if args.accepted is not None and args.accepted < 1:
            parser.error("cost per result requires at least one accepted result")
        config = json.loads(args.config.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        scenarios = config["scenarios"]
        keys = [args.scenario] if args.scenario else list(scenarios)
        if args.scenario and args.scenario not in scenarios:
            parser.error(f"choose a scenario from {', '.join(scenarios)}")
        print(f"AWS Context estimates in USD | {config['region']} | rates checked {config['checked']}")
        print("scenario        units       paid     work   storage  subtotal")
        for key in keys:
            units, paid, work, storage, total = estimate(config, scenarios[key], trial)
            print(f"{key:<12} {units:>9.2f} {paid:>10.2f} {usd(work):>8} "
                  f"{usd(storage):>9} {usd(total):>9}")
            if args.accepted:
                print(f"USD per accepted result = {usd(total / args.accepted, 4)}")
    except (OSError, KeyError, TypeError, ArithmeticError, ValueError) as exc:
        parser.error(f"check calculator inputs ({exc})")


if __name__ == "__main__":
    main()
