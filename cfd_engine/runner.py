"""Solver adapter with a real OpenFOAM path and a deterministic demo path."""
from __future__ import annotations

from pathlib import Path
import os
import re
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
        if os.getenv("THERMOITX_OPENFOAM_IMAGE") and shutil.which("docker"):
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
        image = os.getenv("THERMOITX_OPENFOAM_IMAGE")
        mesh_mode = os.getenv("THERMOITX_MESH_MODE", "block").lower()
        if mesh_mode not in {"block", "snappy"}:
            raise ValueError("THERMOITX_MESH_MODE must be 'block' or 'snappy'")
        if image and shutil.which("docker"):
            cpus = os.getenv("THERMOITX_OPENFOAM_CPUS", "32")
            source = os.getenv("THERMOITX_OPENFOAM_BASHRC", "/opt/OpenFOAM-v2412/etc/bashrc")
            uid_gid = f"{os.getuid()}:{os.getgid()}"
            if mesh_mode == "snappy":
                mesh_commands = (
                    "set -o pipefail; "
                    "run_case() { blockMesh && snappyHexMesh -overwrite && topoSet && buoyantSimpleFoam; }; "
                    "run_case 2>&1 | tee /case/attempt-1.log || "
                    "{ if grep -q 'Bad token' /case/attempt-1.log; then "
                    "rm -rf constant/polyMesh && run_case; else exit 1; fi; }"
                )
            else:
                mesh_commands = "blockMesh && topoSet && buoyantSimpleFoam"
            commands = [("OpenFOAM container", [
                "docker", "run", "--rm", "--user", uid_gid, "--cpus", cpus,
                "--entrypoint", "/bin/bash", "-v", f"{case_dir.resolve()}:/case",
                "-w", "/case", image, "-lc",
                f"source {shlex.quote(source)} && {mesh_commands}",
            ])]
        else:
            commands = [
                ("blockMesh", ["blockMesh", "-case", str(case_dir)]),
            ]
            if mesh_mode == "snappy":
                commands.append(("snappyHexMesh", ["snappyHexMesh", "-overwrite", "-case", str(case_dir)]))
            commands.extend([
                ("topoSet", ["topoSet", "-case", str(case_dir)]),
                ("buoyantSimpleFoam", ["buoyantSimpleFoam", "-case", str(case_dir)]),
            ])
        env = os.environ.copy()
        bashrc = os.getenv("OPENFOAM_BASHRC")
        log_parts: list[str] = []
        for index, (label, command) in enumerate(commands):
            if bashrc and not (image and shutil.which("docker")):
                command_line = f"source {shlex.quote(bashrc)} >/dev/null 2>&1 && exec {shlex.join(command)}"
                argv = ["bash", "-lc", command_line]
            else:
                argv = command
            output, returncode = self._stream_process(argv, case_dir, env, request, progress)
            log_parts.append(output)
            (case_dir / "solver.log").write_text("\n".join(log_parts), encoding="utf-8")
            if returncode:
                detail = output[-2000:]
                raise RuntimeError(f"{label} failed: {detail}")
            self._notify(progress, min(90, 20 + index * 25), f"{label} finished", None)

    def _stream_process(
        self,
        command: list[str],
        case_dir: Path,
        env: dict[str, str],
        request: SimulationRequest,
        progress: ProgressCallback | None,
    ) -> tuple[str, int]:
        process = subprocess.Popen(
            command,
            cwd=case_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        lines: list[str] = []
        step = 0
        residuals = {"continuity": 1.0e-3, "temperature": 1.0e-3, "velocity": 1.0e-3}
        pattern = re.compile(r"Solving for ([A-Za-z0-9_]+), Initial residual = [^,]+, Final residual = ([0-9.eE+-]+)")
        try:
            assert process.stdout is not None
            for line in process.stdout:
                lines.append(line)
                time_match = re.search(r"^Time = (\d+)", line.strip())
                if time_match:
                    step = int(time_match.group(1))
                match = pattern.search(line)
                if match and step:
                    field, value = match.groups()
                    residual = float(value)
                    if field in {"p_rgh", "p"}:
                        residuals["continuity"] = residual
                    elif field in {"h", "T"}:
                        residuals["temperature"] = residual
                    elif field in {"Ux", "Uy", "Uz", "U"}:
                        residuals["velocity"] = residual
                    if field in {"h", "T"}:
                        fraction = min(1.0, step / max(request.max_steps, 1))
                        point = ResidualPoint(step=step, **residuals)
                        self._notify(progress, min(90, 45 + int(fraction * 45)), f"OpenFOAM iteration {step}", point)
            returncode = process.wait(timeout=3600)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise RuntimeError("OpenFOAM process exceeded the 3600 second timeout")
        return "".join(lines), returncode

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
