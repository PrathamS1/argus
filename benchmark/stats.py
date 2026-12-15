from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from .verify import check_pairing, paired_labels, render_results_table

SYSTEM_ORDER = ["vector", "hybrid", "graph_off", "same_budget", "ours"]
SUMMARY_FIELDS = (
    "n",
    "accuracy",
    "macro_f1",
    "not_mentioned_f1",
    "evidence_recall_mean",
    "mean_context_tokens",
    "retrieval_ms_p50",
    "graph_ms_p50",
    "llm_ms_p50",
    "cost_per_q_usd",
    "total_cost_usd",
    "unparsed_count",
    "model_id",
    "commit",
)


def paired_bootstrap_ci(
    y_ours: list[int | bool],
    y_base: list[int | bool],
    *,
    n_resamples: int = 10_000,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Compute paired bootstrap mean accuracy delta (ours - base) and 95% CI."""
    if len(y_ours) != len(y_base):
        raise ValueError(f"Length mismatch: {len(y_ours)} vs {len(y_base)}")
    if not y_ours:
        raise ValueError("Cannot compute bootstrap CI on empty arrays")
    if n_resamples <= 0:
        raise ValueError("n_resamples must be positive")

    ours_arr = np.asarray(y_ours, dtype=np.float64)
    base_arr = np.asarray(y_base, dtype=np.float64)
    diff = ours_arr - base_arr
    n = diff.shape[0]
    observed = float(np.mean(diff))

    rng = np.random.default_rng(seed)
    boot_means = np.empty(n_resamples, dtype=np.float64)
    chunk_size = 2000
    for start in range(0, n_resamples, chunk_size):
        size = min(chunk_size, n_resamples - start)
        idx = rng.integers(0, n, size=(size, n))
        boot_means[start : start + size] = diff[idx].mean(axis=1)

    ci_low, ci_high = np.percentile(boot_means, [2.5, 97.5])
    return observed, float(ci_low), float(ci_high)


def mcnemar_discordant_counts(
    y_ours: list[int | bool],
    y_base: list[int | bool],
) -> tuple[int, int]:
    """Return (ours_only, base_only) discordant pair counts."""
    if len(y_ours) != len(y_base):
        raise ValueError(f"Length mismatch: {len(y_ours)} vs {len(y_base)}")
    ours_only = sum(1 for o, b in zip(y_ours, y_base, strict=True) if bool(o) and not bool(b))
    base_only = sum(1 for o, b in zip(y_ours, y_base, strict=True) if not bool(o) and bool(b))
    return ours_only, base_only


def exact_mcnemar_pvalue(
    y_ours: list[int | bool],
    y_base: list[int | bool],
) -> float:
    """Compute exact two-sided McNemar binomial p-value for paired binary correctness."""
    ours_only, base_only = mcnemar_discordant_counts(y_ours, y_base)
    total_discordant = ours_only + base_only
    if total_discordant == 0:
        return 1.0
    minority = min(ours_only, base_only)
    one_sided = sum(math.comb(total_discordant, i) for i in range(minority + 1)) / (
        2**total_discordant
    )
    return min(1.0, 2.0 * one_sided)


def build_summary_report(
    results_dir: Path,
    split_label: str,
    *,
    n_resamples: int = 10_000,
    seed: int = 42,
) -> dict[str, object]:
    """Aggregate per-system result JSONs and compute paired statistics vs 'ours'."""
    loaded: dict[str, dict[str, object]] = {}
    for sys_name in SYSTEM_ORDER:
        path = results_dir / f"cnli_{split_label}_{sys_name}.json"
        if path.exists():
            loaded[sys_name] = json.loads(path.read_text(encoding="utf-8"))

    if not loaded:
        raise FileNotFoundError(
            f"No cnli_{split_label}_*.json files found in {results_dir}"
        )

    systems_summary: dict[str, dict[str, object]] = {}
    preds_by_sys: dict[str, dict[str, bool]] = {}
    reference = None
    for sys_name, payload in loaded.items():
        labels = paired_labels(payload["predictions"], sys_name)
        if reference is None:
            reference = labels
        else:
            check_pairing(reference, labels, sys_name)
        summary = payload.get("summary", {})
        systems_summary[sys_name] = {
            field: summary.get(field) for field in SUMMARY_FIELDS if field in summary
        }
        preds_by_sys[sys_name] = {
            str(p["example_id"]): bool(p["correct"])
            for p in payload.get("predictions", [])
        }

    comparisons: dict[str, dict[str, object]] = {}
    if "ours" in loaded:
        ours_ids = [str(p["example_id"]) for p in loaded["ours"].get("predictions", [])]
        ours_map = preds_by_sys["ours"]
        for sys_name, base_map in preds_by_sys.items():
            if sys_name == "ours":
                continue
            y_ours = [ours_map[eid] for eid in ours_ids]
            y_base = [base_map[eid] for eid in ours_ids]
            delta, ci_low, ci_high = paired_bootstrap_ci(
                y_ours, y_base, n_resamples=n_resamples, seed=seed
            )
            ours_only, base_only = mcnemar_discordant_counts(y_ours, y_base)
            mcnemar_p = exact_mcnemar_pvalue(y_ours, y_base)
            comparisons[sys_name] = {
                "n_paired": len(ours_ids),
                "delta_pp": round(delta * 100.0, 2),
                "ci95_low_pp": round(ci_low * 100.0, 2),
                "ci95_high_pp": round(ci_high * 100.0, 2),
                "ours_only": ours_only,
                "base_only": base_only,
                "mcnemar_p": round(mcnemar_p, 6),
            }

    report: dict[str, object] = {
        "benchmark": "ContractNLI",
        "split": split_label,
        "n_resamples": n_resamples,
        "seed": seed,
        "systems": systems_summary,
        "comparisons_vs_ours": comparisons,
    }
    out_path = results_dir / f"cnli_{split_label}_summary.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compute paired bootstrap CIs and exact McNemar p-values"
    )
    parser.add_argument("--results-dir", default="benchmark/results")
    parser.add_argument("--split", default="dev50")
    parser.add_argument("--resamples", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    report = build_summary_report(
        results_dir=Path(args.results_dir),
        split_label=args.split,
        n_resamples=args.resamples,
        seed=args.seed,
    )
    print(render_results_table(report))


if __name__ == "__main__":
    main()
