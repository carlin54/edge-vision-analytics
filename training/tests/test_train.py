"""train.py helpers that don't need Ultralytics."""


def test_training_minutes_adds_up_resumed_segments(tmp_path):
    from train import training_minutes

    csv_path = tmp_path / "results.csv"
    # Two segments: 3 epochs (ending at 300 s), then a resume whose clock restarts (ending at 200 s).
    csv_path.write_text("                  epoch,                   time,  metrics/mAP50(B)\n"
                        "1,100,0.5\n2,200,0.6\n3,300,0.7\n4,90,0.72\n5,200,0.74\n")
    assert training_minutes(csv_path) == (round(500 / 60, 1), 5)


def test_training_minutes_without_resume(tmp_path):
    from train import training_minutes

    csv_path = tmp_path / "results.csv"
    csv_path.write_text("epoch,time\n1,60\n2,120\n")
    assert training_minutes(csv_path) == (2.0, 2)
