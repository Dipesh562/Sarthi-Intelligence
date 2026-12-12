from scripts.eval_voice_golden import evaluate_voice_golden


def test_voice_golden_offline_smoke_and_baseline():
    metrics = evaluate_voice_golden(mode="offline")

    assert metrics["mode"] == "offline"
    assert metrics["total_cases"] >= 150
    assert 0.0 <= metrics["intent_accuracy"] <= 1.0
    assert 0.0 <= metrics["qty_unit_exact_match"] <= 1.0
    assert 0.0 <= metrics["top1_sku_accuracy"] <= 1.0
    assert 0.0 <= metrics["ambiguous_detection_rate"] <= 1.0
    assert metrics["p95_latency_ms"] < 250.0
    assert set(metrics["by_language"].keys()) == {"en", "hi", "hinglish", "mr"}

