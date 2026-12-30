"""Solver adapter with a real OpenFOAM path and a deterministic demo path."""
from __future__ import annotations

from pathlib import Path
import os
import shlex
import shutil
import subprocess
import time
from typing import Callable

from .case_generator import CaseGenerator
from .post_processor import PostProcessor
from .schemas import ResidualPoint, SimulationRequest, SimulationResult

ProgressCallback = Callable[[int, str, ResidualPoint | None], None]


class SimulationRunner:
    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir = Path(data_dir or os.getenv("THERMOITX_DATA_DIR", ".thermoitx-data"))
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def run(self, task_id: str, request: SimulationRequest, progress: ProgressCallback | None = None) -> SimulationResult:
        case_dir = self.data_dir / task_id
        self._notify(progress, 5, "Generating parametric STL geometry", None)
        CaseGenerator(request).generate(case_dir)
        use_demo = os.getenv("THERMOITX_DEMO_MODE", "1").lower() not in {"0", "false", "no"}
        solver = "synthetic-demo"
        if not use_demo and self._openfoam_available():
            solver = "buoyantSimpleFoam"
            self._run_openfoam(case_dir, request, progress)
        else:
            self._run_demo(progress, request.max_steps)
        self._notify(progress, 94, "Extracting streamlines and temperature fields", None)
        result = PostProcessor(request).process(case_dir, solver)
        self._notify(progress, 100, "Simulation complete", None)
        return result

    @staticmethod
    def _openfoam_available() -> bool:
        if shutil.which("buoyantSimpleFoam"):
            return True
        bashrc = os.getenv("OPENFOAM_BASHRC")
        if not bashrc:
            return False
        probe = subprocess.run(
            ["bash", "-lc", f"source {shlex.quote(bashrc)} >/dev/null 2>&1 && command -v buoyantSimpleFoam"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return probe.returncode == 0

    def _run_openfoam(self, case_dir: Path, request: SimulationRequest, progress: ProgressCallback | None) -> None:
        commands = [
            ["blockMesh", "-case", str(case_dir)],
            ["snappyHexMesh", "-overwrite", "-case", str(case_dir)],
            ["buoyantSimpleFoam", "-case", str(case_dir)],
        ]
        env = os.environ.copy()
        bashrc = os.getenv("OPENFOAM_BASHRC")
        for index, command in enumerate(commands):
            if bashrc:
                command_line = f"source {shlex.quote(bashrc)} >/dev/null 2>&1 && exec {shlex.join(command)}"
                process = subprocess.run(
                    ["bash", "-lc", command_line],
                    cwd=case_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=3600,
                )
            else:
                process = subprocess.run(
                    command,
                    cwd=case_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=3600,
                )
            if process.returncode:
                raise RuntimeError(f"{command[0]} failed: {process.stderr[-1200:]}")
            self._notify(progress, min(90, 20 + index * 25), f"{command[0]} finished", None)

    @staticmethod
    def _run_demo(progress: ProgressCallback | None, max_steps: int) -> None:
        for step in range(0, min(max_steps, 240) + 1, 20):
            fraction = step / max(max_steps, 1)
            residual = ResidualPoint(step=step, continuity=1e-2 * (0.93 ** step), temperature=3e-3 * (0.94 ** step), velocity=2e-3 * (0.92 ** step))
            SimulationRunner._notify(progress, int(10 + fraction * 80), f"Demo solver iteration {step}", residual)
            time.sleep(0.01)

    @staticmethod
    def _notify(progress: ProgressCallback | None, value: int, message: str, residual: ResidualPoint | None) -> None:
        if progress:
            progress(value, message, residual)
