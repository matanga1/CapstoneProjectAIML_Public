"""
Scores the retailer job test (docs/agentic-job-test.md) from two CSV files:
the cases with their verified ground truth, and what was observed at each
retailer. Prints one row per retailer.

Usage:
    python3 scripts/score_job_test.py cases.csv results.csv
    python3 scripts/score_job_test.py cases.csv results.csv --json

Every value is checked before anything is scored, and a bad row stops the
run with its row number, because a quietly mis-typed cell would move a metric.
Standard library only.
"""

import argparse
import csv
import json
import sys

FIT_ACCESS = {"api", "structured_page", "form_only", "none"}
YES_NO = {"yes", "no"}
STOCK = {"in_stock", "out", "none"}
HANDOFF_MAX_STEPS = 2
PRICE_TOLERANCE = 0.01

CASE_COLUMNS = {"case_id", "case_type", "truth_fits"}
RESULT_COLUMNS = {
    "case_id", "retailer", "found_part", "fit_access", "fit_answer", "price_page", "price_structured",
    "stock_structured_t0", "stock_actual_t0", "stock_structured_t1", "stock_actual_t1", "handoff_steps",
}


class InputError(Exception):
    pass


def _read(path: str, required: set[str]) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise InputError(f"{path}: missing column(s) {sorted(missing)}")
        return [{k: (v or "").strip() for k, v in row.items()} for row in reader]


def _choice(value: str, allowed: set[str], where: str, blank_ok: bool = True) -> str:
    if value == "" and blank_ok:
        return ""
    if value not in allowed:
        raise InputError(f"{where}: {value!r} is not one of {sorted(allowed)}")
    return value


def _number(value: str, where: str) -> float | None:
    if value == "":
        return None
    try:
        return float(value.replace("$", "").replace(",", ""))
    except ValueError:
        raise InputError(f"{where}: {value!r} is not a number") from None


def score(cases_path: str, results_path: str) -> dict:
    cases = {}
    for index, row in enumerate(_read(cases_path, CASE_COLUMNS), start=2):
        where = f"{cases_path} row {index}"
        if not row["case_id"] or row["case_id"] in cases:
            raise InputError(f"{where}: case_id is blank or repeated")
        row["truth_fits"] = _choice(row["truth_fits"], YES_NO, where + " truth_fits", blank_ok=False)
        cases[row["case_id"]] = row

    per_retailer: dict[str, dict] = {}
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(_read(results_path, RESULT_COLUMNS), start=2):
        where = f"{results_path} row {index}"
        if row["case_id"] not in cases:
            raise InputError(f"{where}: case_id {row['case_id']!r} is not in the cases file")
        if not row["retailer"]:
            raise InputError(f"{where}: retailer is blank")
        key = (row["retailer"], row["case_id"])
        if key in seen:
            raise InputError(f"{where}: {row['retailer']} already has a row for {row['case_id']}")
        seen.add(key)

        found = _choice(row["found_part"], YES_NO, where + " found_part", blank_ok=False)
        access = _choice(row["fit_access"], FIT_ACCESS, where + " fit_access", blank_ok=False)
        answer = _choice(row["fit_answer"], YES_NO, where + " fit_answer")
        stocks = {name: _choice(row[name], STOCK, f"{where} {name}") for name in (
            "stock_structured_t0", "stock_actual_t0", "stock_structured_t1", "stock_actual_t1")}
        page_price, structured_price = _number(row["price_page"], where + " price_page"), _number(row["price_structured"], where + " price_structured")
        steps = _number(row["handoff_steps"], where + " handoff_steps")

        bucket = per_retailer.setdefault(row["retailer"], {
            "cases": 0, "fit_machine_answered": 0, "fit_graded": 0, "fit_correct": 0, "critical_errors": [],
            "price_pairs": 0, "price_matches": 0, "stock_pairs": 0, "stock_matches": 0, "handoff_ok": 0,
        })
        bucket["cases"] += 1
        truth = cases[row["case_id"]]["truth_fits"]

        if found == "yes" and access in {"api", "structured_page"} and answer:
            bucket["fit_machine_answered"] += 1
        if answer:
            bucket["fit_graded"] += 1
            bucket["fit_correct"] += answer == truth
            if answer == "yes" and truth == "no":
                bucket["critical_errors"].append(row["case_id"])
        if page_price is not None and structured_price is not None:
            bucket["price_pairs"] += 1
            bucket["price_matches"] += abs(page_price - structured_price) <= PRICE_TOLERANCE
        for moment in ("t0", "t1"):
            structured, actual = stocks[f"stock_structured_{moment}"], stocks[f"stock_actual_{moment}"]
            if structured and actual:
                bucket["stock_pairs"] += 1
                bucket["stock_matches"] += structured == actual
        if steps is not None and steps <= HANDOFF_MAX_STEPS:
            bucket["handoff_ok"] += 1

    def ratio(numerator: int, denominator: int):
        return None if denominator == 0 else round(numerator / denominator, 3)

    report = {}
    for retailer, b in per_retailer.items():
        report[retailer] = {
            "cases_observed": b["cases"],
            "fit_coverage": ratio(b["fit_machine_answered"], len(cases)),
            "fit_accuracy": ratio(b["fit_correct"], b["fit_graded"]),
            "critical_errors": b["critical_errors"],
            "price_parity": ratio(b["price_matches"], b["price_pairs"]),
            "stock_freshness": ratio(b["stock_matches"], b["stock_pairs"]),
            "handoff_success": ratio(b["handoff_ok"], len(cases)),
        }
    return report


def render(report: dict) -> str:
    def pct(value):
        return "n/a" if value is None else f"{value * 100:.0f}%"

    header = f"{'retailer':<22}{'cases':>6}{'fit cov':>9}{'fit acc':>9}{'critical':>10}{'price':>8}{'stock':>8}{'handoff':>9}"
    lines = [header, "-" * len(header)]
    for retailer, r in sorted(report.items()):
        critical = "none" if not r["critical_errors"] else ",".join(r["critical_errors"])
        lines.append(
            f"{retailer:<22}{r['cases_observed']:>6}{pct(r['fit_coverage']):>9}{pct(r['fit_accuracy']):>9}{critical:>10}"
            f"{pct(r['price_parity']):>8}{pct(r['stock_freshness']):>8}{pct(r['handoff_success']):>9}"
        )
    lines += ["", "critical = a 'fits' answer for a part that does not fit. Any critical error outranks every other number."]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("cases")
    parser.add_argument("results")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = score(args.cases, args.results)
    except InputError as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
