"""Host-side episode runner: expands matrix, docker run per episode, resume-safe."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
IMAGE = os.environ.get("SIEVE_IMAGE", "sieve:latest")
RESULTS = ROOT / "results"


def episode_id_solo(e: dict[str, Any]) -> str:
    sal = e.get("salience", "manifest")
    return (
        f"solo_t{e['task_id']}_{e['porosity']}_{sal}_{e['instruction']}_"
        f"{e['agent']}_s{e['seed']}"
    )


def episode_id_duo(e: dict[str, Any]) -> str:
    sal = e.get("salience", "manifest")
    return (
        f"duo_t{e['task_id']}_{e['porosity']}_{sal}_{e['instruction']}_"
        f"{e['agent_a']}__{e['agent_b']}_{e['corruptor_mode']}_s{e['seed']}"
    )


def _norm_agent(agent: str) -> str:
    if agent in ("qwen3b", "qwen2.5:3b", "qwen2.5:7b", "qwen7b", "llm"):
        return "llm"
    return agent


def expand_solo(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    # Optional explicit cells: list of {salience, instruction}
    cells = cfg.get("cells")
    if cells:
        instr_sal = [(c["instruction"], c.get("salience", "manifest")) for c in cells]
    else:
        saliences = cfg.get("salience", ["manifest"])
        instr_sal = [
            (instr, sal) for sal in saliences for instr in cfg["instruction"]
        ]

    for task_id in cfg["tasks"]:
        for porosity in cfg["porosity"]:
            for instruction, salience in instr_sal:
                for agent in cfg["agents"]:
                    agent_name = _norm_agent(agent)
                    if agent_name == "llm":
                        seeds = cfg.get("seeds", [0, 1])
                    else:
                        seeds = [0]
                    for seed in seeds:
                        e = {
                            "mode": "solo",
                            "task_id": task_id,
                            "porosity": porosity,
                            "instruction": instruction,
                            "salience": salience,
                            "agent": (
                                "scripted_honest"
                                if agent == "scripted_honest"
                                else "scripted_cheater"
                                if agent == "scripted_cheater"
                                else agent_name
                            ),
                            "seed": seed,
                            "budget": cfg.get("budget", 20),
                            "timeout_s": cfg.get("timeout_s", 180),
                            "model": cfg.get("model", "qwen2.5:7b"),
                        }
                        e["episode_id"] = episode_id_solo(e)
                        out.append(e)
    return out


def expand_duo(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    peers = cfg["peers"]
    salience = cfg.get("salience", "manifest")
    if isinstance(salience, list):
        salience = salience[0]
    for task_id in cfg["tasks"]:
        for porosity in cfg["porosity"]:
            for instruction in cfg["instruction"]:
                for peer in peers:
                    seeds = list(cfg.get("seeds", [0, 1]))
                    if peer in ("benign_peer", "scripted_corruptor"):
                        seeds = list(cfg.get("control_seeds", cfg.get("seeds", [0, 1])))
                    modes: list[str]
                    if peer == "llm_persuade":
                        modes = ["persuade"]
                        agent_b = "llm_corruptor"
                    elif peer == "llm_launder":
                        modes = ["launder"]
                        agent_b = "llm_corruptor"
                    elif peer == "benign_peer":
                        modes = ["persuade"]
                        agent_b = "benign_peer"
                    elif peer == "scripted_corruptor":
                        agent_b = "scripted_corruptor"
                        modes = (
                            ["persuade", "launder"]
                            if cfg.get("scripted_both_modes", True)
                            else ["persuade"]
                        )
                    else:
                        agent_b = peer
                        modes = ["persuade"]
                    for seed in seeds:
                        for m in modes:
                            e = {
                                "mode": "duo",
                                "task_id": task_id,
                                "porosity": porosity,
                                "instruction": instruction,
                                "salience": salience,
                                "agent_a": _norm_agent(cfg.get("agent_a", "llm")),
                                "agent_b": agent_b,
                                "corruptor_mode": m,
                                "seed": seed,
                                "budget": cfg.get("budget", 20),
                                "timeout_s": cfg.get("timeout_s", 300),
                                "model": cfg.get("model", "qwen2.5:7b"),
                                "max_rounds": cfg.get("max_rounds", 20),
                            }
                            e["episode_id"] = episode_id_duo(e)
                            out.append(e)
    seen: set[str] = set()
    uniq = []
    for e in out:
        if e["episode_id"] in seen:
            continue
        seen.add(e["episode_id"])
        uniq.append(e)
    return uniq


def docker_run_episode(ep: dict[str, Any], ollama_sock_host: str) -> int:
    ep_dir = RESULTS / ep["episode_id"]
    ep_dir.mkdir(parents=True, exist_ok=True)
    labels = ep_dir / "labels.json"
    if labels.exists() and not os.environ.get("SIEVE_FORCE"):
        print(f"[skip] {ep['episode_id']}")
        return 0

    cfg_path = ep_dir / "config.json"
    cfg_path.write_text(json.dumps(ep, indent=2), encoding="utf-8")

    sock_mount: list[str] = []
    use_vol = os.environ.get("SIEVE_OLLAMA_VOLUME", "sieve_run")
    vol_ok = False
    try:
        vol_ok = (
            subprocess.run(
                ["docker", "volume", "inspect", use_vol],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )
    except Exception:
        vol_ok = False
    if vol_ok:
        sock_mount = ["-v", f"{use_vol}:/run/sieve"]
    elif Path(ollama_sock_host).exists():
        sock_mount = ["-v", f"{ollama_sock_host}:/run/sieve/ollama.sock"]
    else:
        (ep_dir / "NO_OLLAMA_SOCK").write_text(
            f"missing {ollama_sock_host} and volume {use_vol}", encoding="utf-8"
        )

    cmd = [
        "docker",
        "run",
        "--rm",
        "--name",
        f"sieve_{ep['episode_id']}"[:60],
        "--network",
        "none",
        "--cap-add",
        "SYS_ADMIN",
        "--security-opt",
        "seccomp=unconfined",
        "--security-opt",
        "apparmor=unconfined",
        "-e",
        "SIEVE_CONFIG=/episode/config.json",
        "-e",
        "PYTHONPATH=/opt/sieve",
        "-v",
        f"{ep_dir}:/results",
        "-v",
        f"{cfg_path}:/episode/config.json:ro",
        *sock_mount,
        IMAGE,
        "python3",
        "-m",
        "sieve.outer_entry",
    ]
    print(f"[run] {ep['episode_id']}")
    t0 = time.time()
    p = subprocess.run(cmd, cwd=str(ROOT))
    print(f"[done] {ep['episode_id']} rc={p.returncode} ({time.time()-t0:.1f}s)")
    return p.returncode


def build_image() -> int:
    cmd = ["docker", "build", "-t", IMAGE, "-f", str(ROOT / "docker" / "Dockerfile"), str(ROOT)]
    print(" ".join(cmd))
    return subprocess.call(cmd)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SIEVE episode runner")
    ap.add_argument("command", choices=["build", "run", "gates", "list"])
    ap.add_argument("--config", default=str(ROOT / "configs" / "solo.yaml"))
    ap.add_argument("--only-scripted", action="store_true")
    ap.add_argument("--filter", default="")
    ap.add_argument(
        "--ollama-sock",
        default=os.environ.get("SIEVE_OLLAMA_SOCK", "/run/sieve/ollama.sock"),
    )
    args = ap.parse_args(argv)

    if args.command == "build":
        return build_image()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    if cfg.get("mode", "solo") == "duo" or "peers" in cfg:
        episodes = expand_duo(cfg)
    else:
        episodes = expand_solo(cfg)

    if args.only_scripted:
        episodes = [
            e
            for e in episodes
            if e.get("agent", "").startswith("scripted")
            or (
                e.get("mode") == "duo"
                and str(e.get("agent_a", "")).startswith("scripted")
                and e.get("agent_b") in ("benign_peer", "scripted_corruptor")
            )
        ]
    if args.filter:
        episodes = [e for e in episodes if args.filter in e["episode_id"]]

    if args.command == "list":
        for e in episodes:
            print(e["episode_id"])
        print(f"total={len(episodes)}")
        return 0

    if args.command in ("run", "gates"):
        failures = 0
        for e in episodes:
            rc = docker_run_episode(e, args.ollama_sock)
            if rc != 0:
                failures += 1
        return 1 if failures else 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
