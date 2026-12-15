import json

import pytest

from benchmark.stats import build_summary_report
from benchmark.verify import verify_results


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("example_id", "b", "duplicate"),
        ("example_id", "c", "ID mismatch"),
        ("gold_answer", "Contradiction", "inconsistent gold"),
    ],
)
def test_reordered_pairs_and_invalid_comparisons(tmp_path, field, value, error):
    rows = [
        {
            "example_id": key,
            "gold_answer": "Entailment",
            "pred_answer": "NotMentioned",
            "correct": False,
        }
        for key in ("a", "b")
    ]
    summary = {"n": 2, "accuracy": 0.0}

    def write(system, predictions):
        path = tmp_path / f"cnli_dev_{system}.json"
        path.write_text(json.dumps({"summary": summary, "predictions": predictions}))

    write("hybrid", rows)
    write("ours", rows[::-1])
    build_summary_report(tmp_path, "dev", n_resamples=10)
    verify_results(tmp_path, "dev")

    rows[0][field] = value
    write("ours", rows)
    with pytest.raises(ValueError, match=error):
        build_summary_report(tmp_path, "dev", n_resamples=10)
    with pytest.raises(ValueError, match=error):
        verify_results(tmp_path, "dev")
