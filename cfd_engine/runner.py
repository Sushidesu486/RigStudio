"""Solver adapter with a real OpenFOAM path and an explicit demo-only path."""
from __future__ import annotations

from pathlib import Path
import math
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from typing import Callable

from .case_generator import CaseGenerator
from .post_processor import PostProcessor
from .schemas import ResidualPoint, SimulationRequest, SimulationResult

ProgressCallback = Callable[[int, str, ResidualPoint | None], None]

# Guard a700's 62 GiB / 0-swap RAM by running at most one real OpenFOAM solve
# at a time inside this process.
_OPENFOAM_SOLVE_LOCK = threading.Lock()


class SimulationStageError(RuntimeError):
    """Structured simulation failure carrying a machine-readable stage."""

    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage


def is_demo_mode() -> bool:
    return os.getenv("THERMOITX_DEMO_MODE", "1").strip().lower() not in {"0", "false", "no"}


def openfoam_memory_limit() -> str:
    return os.getenv("RIGSTUDIO_OPENFOAM_MEMORY", os.getenv("THERMOITX_OPENFOAM_MEMORY", "38g")).strip()


def openfoam_cpuset() -> str:
    return os.getenv("RIGSTUDIO_OPENFOAM_CPUSET", os.getenv("THERMOITX_OPENFOAM_CPUSET", "")).strip()


def openfoam_timeout_seconds() -> int | None:
    raw = os.getenv("RIGSTUDIO_OPENFOAM_TIMEOUT_S", os.getenv("THERMOITX_OPENFOAM_TIMEOUT_S", "")).strip()
    if not raw:
        return None
    value = int(raw)
    return value if value > 0 else None


class SimulationRunner:
    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir = Path(data_dir or os.getenv("THERMOITX_DATA_DIR", ".thermoitx-data"))
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def run(self, task_id: str, request: SimulationRequest, progress: ProgressCallback | None = None) -> SimulationResult:
        case_dir = self.data_dir / task_id
        self._notify(progress, 5, "Generating OpenFOAM case and STL geometry", None)
        try:
            CaseGenerator(request).generate(case_dir)
        except Exception as exc:
            raise SimulationStageError("case_generation", f"Case generation failed: {exc}") from exc

        use_demo = is_demo_mode()
        if use_demo:
            solver = "synthetic-demo"
            self._run_demo(progress, request.max_steps)
        else:
            if not self._openfoam_available():
                raise SimulationStageError(
                    "solver_unavailable",
                    "OpenFOAM solver is unavailable while THERMOITX_DEMO_MODE=0; refusing to return synthetic results",
                )
            solver = "buoyantSimpleFoam"
            with _OPENFOAM_SOLVE_LOCK:
                self._run_openfoam(case_dir, request, progress)

        self._notify(progress, 94, "Extracting streamlines and temperature fields", None)
        try:
            result = PostProcessor(request).process(case_dir, solver)
        except SimulationStageError:
            raise
        except Exception as exc:
            raise SimulationStageError("postprocess", f"Post-processing failed: {exc}") from exc

        if solver == "buoyantSimpleFoam" and result.summary.converged is False:
            raise SimulationStageError(
                "unconverged",
                f"OpenFOAM reached {result.summary.iterations or request.max_steps} iterations without meeting convergence eps; diagnostic case preserved in {case_dir}",
            )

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

    def _build_docker_command(self, case_dir: Path, image: str, mesh_commands: str) -> list[str]:
        cpus = os.getenv("THERMOITX_OPENFOAM_CPUS", "32").strip()
        source = os.getenv("THERMOITX_OPENFOAM_BASHRC", "/opt/OpenFOAM-v2412/etc/bashrc")
        uid_gid = f"{os.getuid()}:{os.getgid()}"
        command = [
            "docker", "run", "--rm", "--user", uid_gid,
        ]
        if cpus:
            command.extend(["--cpus", cpus])
        cpuset = openfoam_cpuset()
        if cpuset:
            command.extend(["--cpuset-cpus", cpuset])
        memory = openfoam_memory_limit()
        if memory:
            # Pin both memory and memory-swap to the same cap so containers
            # never spill or trigger host-wide OOM on 0-swap nodes.
            command.extend(["--memory", memory, "--memory-swap", memory])
        command.extend([
            "--entrypoint", "/bin/bash",
            "-v", f"{case_dir.resolve()}:/case",
            "-w", "/case",
            image, "-lc",
            f"source {shlex.quote(source)} && {mesh_commands}",
        ])
        return command

    def _run_openfoam(self, case_dir: Path, request: SimulationRequest, progress: ProgressCallback | None) -> None:
        image = os.getenv("THERMOITX_OPENFOAM_IMAGE")
        mesh_mode = os.getenv("THERMOITX_MESH_MODE", "block").lower()
        if mesh_mode not in {"block", "snappy"}:
            raise SimulationStageError("case_generation", "THERMOITX_MESH_MODE must be 'block' or 'snappy'")
        if image and shutil.which("docker"):
            if mesh_mode == "snappy":
                mesh_commands = (
                    "set -o pipefail; "
                    "blockMesh && snappyHexMesh -overwrite && topoSet && buoyantSimpleFoam"
                )
            else:
                mesh_commands = "set -o pipefail; blockMesh && topoSet && buoyantSimpleFoam"
            commands = [("OpenFOAM container", self._build_docker_command(case_dir, image, mesh_commands))]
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
            output, returncode, diverged = self._stream_process(argv, case_dir, env, request, progress)
            log_parts.append(output)
            (case_dir / "solver.log").write_text("\n".join(log_parts), encoding="utf-8")
            if diverged:
                raise SimulationStageError("solver_diverged", f"{label} diverged: {output[-2000:]}")
            if returncode:
                stage = "mesh" if label in {"blockMesh", "snappyHexMesh", "topoSet"} else "solver"
                raise SimulationStageError(stage, f"{label} failed (exit {returncode}): {output[-2000:]}")
            self._notify(progress, min(90, 20 + index * 25), f"{label} finished", None)

    def _stream_process(
        self,
        command: list[str],
        case_dir: Path,
        env: dict[str, str],
        request: SimulationRequest,
        progress: ProgressCallback | None,
    ) -> tuple[str, int, bool]:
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
        diverged = False
        residuals = {"continuity": 1.0e-3, "temperature": 1.0e-3, "velocity": 1.0e-3}
        pattern = re.compile(r"Solving for ([A-Za-z0-9_]+), Initial residual = [^,]+, Final residual = ([0-9.eE+-]+|nan|inf)", re.IGNORECASE)
        timeout_s = openfoam_timeout_seconds()
        try:
            assert process.stdout is not None
            for line in process.stdout:
                lines.append(line)
                if "Floating point exception" in line or "FOAM FATAL" in line:
                    diverged = True
                time_match = re.search(r"^Time = (\d+)", line.strip())
                if time_match:
                    step = int(time_match.group(1))
                match = pattern.search(line)
                if match and step:
                    field, raw_value = match.groups()
                    try:
                        residual = float(raw_value)
                    except ValueError:
                        residual = float("nan")
                    if not math.isfinite(residual) or residual > 1e3:
                        diverged = True
                        process.kill()
                        break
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
            returncode = process.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            process.wait()
            raise SimulationStageError("timeout", f"OpenFOAM process exceeded the {timeout_s} second timeout") from exc
        return "".join(lines), returncode, diverged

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
