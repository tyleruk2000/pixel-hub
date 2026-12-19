"""Only report measured frame times when preparing a panel benchmark."""

import runpy
from pathlib import Path

import pytest

bench = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "benchmark.py"))


def test_failed_render_does_not_count_as_a_sample() -> None:
    samples: list[float] = []

    def fail() -> None:
        raise RuntimeError("render failed")

    with pytest.raises(RuntimeError, match="render failed"):
        bench["_timed"](fail, samples)()
    assert not samples
    bench["_timed"](lambda: None, samples)()
    assert len(samples) == 1


def test_report_distinguishes_partial_and_missing_measurements() -> None:
    startup = bench["Startup"](1, 2, 30, 1, 10, 32)
    summary = bench["_summarize"]
    timings = [
        summary("clock", [0.001, 0.002], 2, ""),
        summary("weather", [0.003], 2, "health degraded"),
        summary("rail", [], 2, ""),
    ]
    report = bench["report"](startup, timings, (128, 64), live=False)
    assert "SIM" in report
    assert "| clock | 2 | 1.50 ms | 2.00 ms | 2.00 ms |" in report
    assert (
        "| weather | 1 | 3.00 ms | 3.00 ms | 3.00 ms | incomplete (1/2), health degraded" in report
    )
    assert "| rail | 0 | -- | -- | -- | incomplete (0/2)" in report


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--idle-seconds", "0"),
        ("--idle-seconds", "nan"),
        ("--idle-seconds", "inf"),
        ("--width", "0"),
        ("--height", "-1"),
        ("--renders", "0"),
    ],
)
def test_invalid_run_rejected_before_startup(
    option: str, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("started a server for invalid input")

    main = bench["main"]
    monkeypatch.setitem(main.__globals__, "measure_startup", unexpected)
    with pytest.raises(SystemExit) as result:
        main([option, value])
    assert result.value.code == 2
