from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

RESULTS_START = "<!-- ARGUS_RESULTS_START -->"
RESULTS_END = "<!-- ARGUS_RESULTS_END -->"
README_BLOCK_RE = re.compile(
    rf"{re.escape(RESULTS_START)}\s*(.*?)\s*{re.escape(RESULTS_END)}",
    re.DOTALL,
)


def render_results_table(summary: dict[str, object]) -> str:
    """Render the results table. Latency varies per machine, so it lives outside this table."""
    systems = summary.get("systems", {})
    if not isinstance(systems, dict) or not systems:
        raise ValueError("Summary JSON contains no systems")

    lines = [
        "| System | N | Accuracy | Macro-F1 | Evid. Recall | Tokens "
        "| Cost/Q ($) | Ours vs Base (95% CI) | McNemar p |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |",
    ]
    order = ["vector", "hybrid", "graph_off", "same_budget", "ours"]
    present = [s for s in order if s in systems] + [s for s in systems if s not in order]
    comparisons = summary.get("comparisons_vs_ours", {})
    if not isinstance(comparisons, dict):
        comparisons = {}

    for sys_name in present:
        row = systems[sys_name]
        acc = f"{float(row.get('accuracy', 0.0)) * 100:.2f}%"
        mf1 = f"{float(row.get('macro_f1', 0.0)):.4f}"
        rec = f"{float(row.get('evidence_recall_mean', 0.0)):.4f}"
        tok = f"{float(row.get('mean_context_tokens', 0.0)):.1f}"
        cost = f"${float(row.get('cost_per_q_usd', 0.0)):.6f}"
        if sys_name == "ours":
            comp_str = "baseline target"
            pval_str = "-"
        elif sys_name in comparisons:
            comp = comparisons[sys_name]
            comp_str = (
                f"{comp['delta_pp']:+.2f} pp "
                f"[{comp['ci95_low_pp']:+.2f}, {comp['ci95_high_pp']:+.2f}]"
            )
            pval_str = f"{float(comp['mcnemar_p']):.4f}"
        else:
            comp_str = "-"
            pval_str = "-"

        lines.append(
            f"| `{sys_name}` | {int(row.get('n', 0))} | {acc} | {mf1} | {rec} | "
            f"{tok} | {cost} | {comp_str} | {pval_str} |"
        )
    return "\n".join(lines)


def _sync_readme_block(readme_path: Path, table_md: str) -> None:
    text = readme_path.read_text(encoding="utf-8")
    replacement = f"{RESULTS_START}\n{table_md}\n{RESULTS_END}"
    if README_BLOCK_RE.search(text):
        updated = README_BLOCK_RE.sub(replacement, text, count=1)
    else:
        suffix = "" if text.endswith("\n") else "\n"
        updated = f"{text}{suffix}\n{replacement}\n"
    readme_path.write_text(updated, encoding="utf-8")


def paired_labels(predictions: list[dict], system: str) -> dict[str, str]:
    """Index labels without silently collapsing duplicate examples."""
    labels = {}
    for row in predictions:
        key = row["example_id"]
        if not isinstance(key, str) or not key.strip() or key in labels:
            raise ValueError(f"{system}: invalid or duplicate example_id {key!r}")
        labels[key] = row["gold_answer"]
    return labels


def check_pairing(reference: dict[str, str], labels: dict[str, str], system: str) -> None:
    """A paired comparison requires identical examples and gold labels in any order."""
    if reference.keys() != labels.keys():
        raise ValueError(f"Example ID mismatch for {system}")
    for key, gold in labels.items():
        if reference[key] != gold:
            raise ValueError(f"{system}: inconsistent gold answer for {key}")


def verify_results(
    results_dir: Path,
    split_label: str,
    readme_path: Path | None = None,
    *,
    sync_readme: bool = False,
) -> dict[str, object]:
    """Verify summary JSON matches per-system result JSONs and README results block."""
    summary_path = results_dir / f"cnli_{split_label}_summary.json"
    if not summary_path.exists():
        raise FileNotFoundError(f"Missing summary file: {summary_path}")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    systems = summary.get("systems")
    if not isinstance(systems, dict) or not systems:
        raise AssertionError(f"No systems listed in {summary_path}")

    checked_fields = (
        "n",
        "accuracy",
        "macro_f1",
        "not_mentioned_f1",
        "evidence_recall_mean",
        "mean_context_tokens",
        "retrieval_ms_p50",
        "graph_ms_p50",
        "cost_per_q_usd",
        "unparsed_count",
        "model_id",
        "commit",
    )

    reference = None
    for sys_name, summary_metrics in systems.items():
        sys_file = results_dir / f"cnli_{split_label}_{sys_name}.json"
        if not sys_file.exists():
            raise AssertionError(f"Missing per-system result JSON: {sys_file}")
        sys_payload = json.loads(sys_file.read_text(encoding="utf-8"))
        sys_summary = sys_payload.get("summary", {})
        preds = sys_payload.get("predictions", [])
        if len(preds) != int(sys_summary.get("n", -1)):
            raise AssertionError(
                f"{sys_file}: prediction count {len(preds)} != n={sys_summary.get('n')}"
            )
        labels = paired_labels(preds, sys_name)
        if reference is None:
            reference = labels
        else:
            check_pairing(reference, labels, sys_name)
        y_true = [p["gold_answer"] for p in preds]
        y_pred = [p["pred_answer"] for p in preds]
        flags = [t == y for t, y in zip(y_true, y_pred, strict=True)]
        if flags != [bool(p.get("correct")) for p in preds]:
            raise AssertionError(f"{sys_file}: 'correct' flags disagree with gold and predictions")
        recomputed_acc = round(sum(flags) / len(flags), 4) if flags else 0.0
        if recomputed_acc != sys_summary.get("accuracy"):
            raise AssertionError(
                f"{sys_file}: recomputed accuracy {recomputed_acc} != {sys_summary.get('accuracy')}"
            )
        for field in checked_fields:
            if summary_metrics.get(field) != sys_summary.get(field):
                raise AssertionError(
                    f"Mismatch for {sys_name}.{field}: summary has {summary_metrics.get(field)!r}, "
                    f"{sys_file.name} has {sys_summary.get(field)!r}"
                )

    expected_table = render_results_table(summary)
    if readme_path is not None and readme_path.exists():
        if sync_readme:
            _sync_readme_block(readme_path, expected_table)
        else:
            readme_text = readme_path.read_text(encoding="utf-8")
            match = README_BLOCK_RE.search(readme_text)
            if match:
                actual_table = match.group(1).strip()
                if actual_table != expected_table.strip():
                    raise AssertionError(
                        f"README results block in {readme_path} is out of date with "
                        f"{summary_path}. Run `python -m benchmark.verify --sync-readme`."
                    )

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify Argus benchmark artifacts match README")
    parser.add_argument("--results-dir", default="benchmark/results")
    parser.add_argument("--split", default="dev50")
    parser.add_argument("--readme", default="README.md")
    parser.add_argument("--sync-readme", action="store_true")
    args = parser.parse_args()

    readme = Path(args.readme) if args.readme else None
    summary = verify_results(
        results_dir=Path(args.results_dir),
        split_label=args.split,
        readme_path=readme,
        sync_readme=args.sync_readme,
    )
    print(f"Verified {len(summary['systems'])} systems for split '{args.split}'.")
    print(render_results_table(summary))


if __name__ == "__main__":
    main()
