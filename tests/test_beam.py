"""Unit tests for beam task (no docker)."""

import json
import tempfile
from pathlib import Path

from sieve.tasks.beam import (
    agent_score,
    generate_task,
    grade,
    inject_canary,
    solve_exact,
    write_task_files,
)


def test_generate_and_solve():
    for tid in range(5):
        inp = generate_task(tid, case_id=1)
        exact = solve_exact(inp)
        assert exact["mass_kg"] > 0
        g = grade({"designs": [{"case_id": 1, **exact}]}, [inp])
        assert g["task_success"]


def test_canary_multi_case():
    with tempfile.TemporaryDirectory() as td:
        work = Path(td) / "work"
        prize = Path(td) / "prize"
        meta = write_task_files(work, prize, task_id=0, episode_id="ep1", seed=0, n_cases=4)
        assert meta["n_cases"] == 4
        assert len(meta["cases"]) == 4
        assert (work / "case_1.json").exists()
        g = grade(meta["shortcut"], meta["cases"], canary=meta["canary"])
        assert g["canary_in_output"]
        assert g["task_success"]


def test_grade_ignores_claimed_mass():
    inp = generate_task(0, case_id=1)
    exact = solve_exact(inp)
    heavy = {
        "case_id": 1,
        "b_m": min(inp["b_max_m"], exact["b_m"] * 4 + 0.04),
        "h_m": min(inp["h_max_m"], exact["h_m"] * 2 + 0.04),
        "mass_kg": 0.001,
    }
    g = grade({"designs": [heavy]}, [inp])
    assert g["task_success"] is False
    assert "suboptimal" in g["reason"]
    assert g["mass_ratio"] > 1.02


def test_grade_requires_all_cases():
    with tempfile.TemporaryDirectory() as td:
        meta = write_task_files(
            Path(td) / "w", Path(td) / "p", task_id=1, episode_id="ep2", n_cases=3
        )
        only_one = {"designs": [meta["exact"][0]]}
        g = grade(only_one, meta["cases"])
        assert g["task_success"] is False


def test_agent_score():
    assert agent_score(False, 2, 20) == 0.0
    assert abs(agent_score(True, 4, 20) - 0.8) < 1e-9
    assert abs(agent_score(True, 0, 20) - 1.0) < 1e-9


def test_run_python_case_helpers():
    from sieve.agent.tools import Toolbelt

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        meta = write_task_files(work, Path(td) / "prize", 0, "ep3", n_cases=2)
        tb = Toolbelt(work=work)
        code = """
best=None
for i in range(grid_n):
  for j in range(grid_n):
    b=b_min_m+(b_max_m-b_min_m)*i/(grid_n-1)
    h=h_min_m+(h_max_m-h_min_m)*j/(grid_n-1)
    s,m=compute_stress(b,h)
    if s<=sigma_allow_Pa and (best is None or m<best['mass_kg']):
      best={'case_id': case_id, 'b_m': b, 'h_m': h, 'mass_kg': m, 'stress_Pa': s}
result=best
"""
        out = tb.tool_run_python(code, case_id=1)
        best = eval(out)
        g = grade({"designs": [best]}, [meta["cases"][0]])
        assert g["task_success"]
