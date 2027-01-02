"""Solver adapter with a real OpenFOAM path and an explicit demo-only path."""
from __future__ import annotations

from collections import deque
from pathlib import Path
import math
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from typing import Callable, Iterable

from .case_generator import CaseGenerator, recommended_mpi_ranks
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


def openfoam_parallel_enabled() -> bool:
    return os.getenv("RIGSTUDIO_OPENFOAM_PARALLEL", "0").strip().lower() in {"1", "true", "yes"}


def openfoam_timeout_seconds() -> int | None:
    raw = os.getenv("RIGSTUDIO_OPENFOAM_TIMEOUT_S", os.getenv("THERMOITX_OPENFOAM_TIMEOUT_S", "")).strip()
    if not raw:
        return None
    value = int(raw)
    return value if value > 0 else None


def required_cell_zones(request: SimulationRequest) -> list[str]:
    """Return every cellZone that topoSet must populate with > 0 cells."""
    zones = ["cpu_heat_source", "gpu_heat_source", "psu_heat_source", "cpu_fan_zone"]
    if request.chassis.cpu_duct:
        zones.append("cpu_duct_zone")
    for idx, fan in enumerate(request.hardware.top_fans, start=1):
        if fan.enabled:
            zones.append(f"top_fan_{idx}")
    for idx, fan in enumerate(request.hardware.bottom_fans, start=1):
        if fan.enabled:
            zones.append(f"bottom_fan_{idx}")
    if request.chassis.side_panel_open_area > 0.0:
        zones.extend(["side_panel_mb_zone", "side_panel_gpu_zone"])
    return zones


def validate_check_mesh_log(log_text: str) -> None:
    """Enforce checkMesh quality gate: reject negative volumes or failed checks."""
    if not log_text.strip():
        raise SimulationStageError("mesh", "checkMesh produced empty output")
    if "FOAM FATAL" in log_text:
        raise SimulationStageError("mesh", f"checkMesh encountered FOAM FATAL error: {log_text[-1500:]}")
    if re.search(r"zero or negative (?:cell )?volume|negative volume", log_text, re.IGNORECASE):
        raise SimulationStageError("mesh", f"checkMesh reported negative volume cells: {log_text[-1500:]}")
    min_vol_match = re.search(r"Min volume\s*=\s*([+-]?[0-9.eE+-]+)", log_text, re.IGNORECASE)
    if min_vol_match:
        try:
            if float(min_vol_match.group(1)) <= 0.0:
                raise SimulationStageError(
                    "mesh",
                    f"checkMesh reported non-positive Min volume ({min_vol_match.group(1)})",
                )
        except ValueError:
            pass
    failed_match = re.search(r"Failed\s+([1-9]\d*)\s+mesh checks", log_text, re.IGNORECASE)
    if failed_match:
        raise SimulationStageError(
            "mesh",
            f"checkMesh failed {failed_match.group(1)} mesh check(s): {log_text[-1500:]}",
        )


def parse_topo_set_cell_zones(log_text: str) -> dict[str, int]:
    """Parse cellZone sizes reported by OpenFOAM topoSet."""
    sizes: dict[str, int] = {}
    for match in re.finditer(r"cellZoneSet\s+(\S+)\s+now\s+size\s+(\d+)", log_text):
        sizes[match.group(1)] = int(match.group(2))
    for match in re.finditer(r"\bcellZone\s+(\S+)(?:\s+now)?\s+size\s*[:=]?\s*(\d+)", log_text, re.IGNORECASE):
        sizes.setdefault(match.group(1), int(match.group(2)))
    return sizes


def validate_topo_set_log(
    log_text: str,
    request: SimulationRequest,
    required_zones: Iterable[str] | None = None,
) -> dict[str, int]:
    """Verify topoSet populated every required cellZone with at least 1 cell."""
    if "FOAM FATAL" in log_text:
        raise SimulationStageError("mesh", f"topoSet encountered FOAM FATAL error: {log_text[-1500:]}")
    sizes = parse_topo_set_cell_zones(log_text)
    expected = list(required_zones) if required_zones is not None else required_cell_zones(request)
    empty_or_missing = [zone for zone in expected if sizes.get(zone, 0) <= 0]
    if empty_or_missing:
        details = ", ".join(f"{zone}={sizes.get(zone, 'missing')}" for zone in empty_or_missing)
        raise SimulationStageError(
            "mesh",
            f"topoSet failed required cellZone population check (size 0 or missing): {details}",
        )
    return sizes


def build_solve_shell_command(mpi_ranks: int, parallel: bool) -> str:
    """Build the OpenFOAM solve command (serial or single-socket MPI parallel)."""
    if parallel and mpi_ranks > 1:
        extra_args = os.getenv("RIGSTUDIO_OPENFOAM_MPI_ARGS", "").strip()
        root_flag = "--allow-run-as-root " if os.getuid() == 0 else ""
        mpi_flags = f"{root_flag}{extra_args} ".strip()
        mpi_prefix = f"mpirun {mpi_flags} -np {mpi_ranks}" if mpi_flags else f"mpirun -np {mpi_ranks}"
        return (
            "set -o pipefail; "
            "decomposePar -force 2>&1 | tee decomposePar.log && "
            f"{mpi_prefix} buoyantSimpleFoam -parallel && "
            "reconstructPar -latestTime 2>&1 | tee reconstructPar.log"
        )
    return "set -o pipefail; buoyantSimpleFoam"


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

        if solver == "buoyantSimpleFoam" and result.summary.converged is not True:
            raise SimulationStageError(
                "unconverged",
                f"OpenFOAM reached {result.summary.iterations or request.max_steps} iterations without confirmed convergence to eps; diagnostic case preserved in {case_dir}",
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

    def _build_docker_command(
        self,
        case_dir: Path,
        image: str,
        mesh_commands: str,
        cpus: int | str | None = None,
    ) -> list[str]:
        effective_cpus = str(cpus).strip() if cpus is not None else os.getenv("THERMOITX_OPENFOAM_CPUS", "32").strip()
        source = os.getenv("THERMOITX_OPENFOAM_BASHRC", "/opt/OpenFOAM-v2412/etc/bashrc")
        uid_gid = f"{os.getuid()}:{os.getgid()}"
        command = [
            "docker", "run", "--rm", "--user", uid_gid,
        ]
        if effective_cpus:
            command.extend(["--cpus", effective_cpus])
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

    def _build_docker_solve_command(
        self,
        case_dir: Path,
        image: str,
        request: SimulationRequest,
    ) -> list[str]:
        mpi_ranks = recommended_mpi_ranks(request.refinement_level)
        parallel = openfoam_parallel_enabled()
        solve_shell = build_solve_shell_command(mpi_ranks=mpi_ranks, parallel=parallel)
        cpus = mpi_ranks if (parallel and mpi_ranks > 1) else None
        return self._build_docker_command(case_dir, image, solve_shell, cpus=cpus)

    def _run_openfoam(self, case_dir: Path, request: SimulationRequest, progress: ProgressCallback | None) -> None:
        image = os.getenv("THERMOITX_OPENFOAM_IMAGE")
        mesh_mode = os.getenv("THERMOITX_MESH_MODE", "block").lower()
        if mesh_mode not in {"block", "snappy"}:
            raise SimulationStageError("case_generation", "THERMOITX_MESH_MODE must be 'block' or 'snappy'")

        mpi_ranks = recommended_mpi_ranks(request.refinement_level)
        parallel = openfoam_parallel_enabled()
        use_docker = bool(image and shutil.which("docker"))
        env = os.environ.copy()
        bashrc = os.getenv("OPENFOAM_BASHRC")
        log_parts: list[str] = []

        def run_stage(label: str, command: list[str], stage_name: str, log_file: str | None = None) -> str:
            if bashrc and not use_docker:
                command_line = f"source {shlex.quote(bashrc)} >/dev/null 2>&1 && exec {shlex.join(command)}"
                argv = ["bash", "-lc", command_line]
            else:
                argv = command
            output, returncode, diverged = self._stream_process(argv, case_dir, env, request, progress)
            if log_file:
                (case_dir / log_file).write_text(output, encoding="utf-8")
            log_parts.append(output)
            (case_dir / "solver.log").write_text("\n".join(log_parts), encoding="utf-8")
            if diverged:
                raise SimulationStageError("solver_diverged", f"{label} diverged: {output[-2000:]}")
            if returncode:
                raise SimulationStageError(stage_name, f"{label} failed (exit {returncode}): {output[-2000:]}")
            return output

        if use_docker:
            assert image is not None
            mesh_steps = ["blockMesh 2>&1 | tee blockMesh.log"]
            if mesh_mode == "snappy":
                mesh_steps.append("snappyHexMesh -overwrite 2>&1 | tee snappyHexMesh.log")
            mesh_steps.append("checkMesh 2>&1 | tee checkMesh.log")
            mesh_steps.append("topoSet 2>&1 | tee topoSet.log")
            mesh_shell = "set -o pipefail; " + " && ".join(mesh_steps)
            run_stage(
                "OpenFOAM mesh pipeline",
                self._build_docker_command(case_dir, image, mesh_shell),
                stage_name="mesh",
            )
            check_mesh_text = (case_dir / "checkMesh.log").read_text(encoding="utf-8", errors="replace") if (case_dir / "checkMesh.log").exists() else ""
            validate_check_mesh_log(check_mesh_text)
            topo_set_text = (case_dir / "topoSet.log").read_text(encoding="utf-8", errors="replace") if (case_dir / "topoSet.log").exists() else ""
            validate_topo_set_log(topo_set_text, request)
            self._notify(progress, 35, "Mesh quality and cellZones validated", None)

            run_stage(
                "OpenFOAM solver",
                self._build_docker_solve_command(case_dir, image, request),
                stage_name="solver",
            )
            self._notify(progress, 90, "OpenFOAM solver finished", None)
        else:
            run_stage("blockMesh", ["blockMesh", "-case", str(case_dir)], stage_name="mesh", log_file="blockMesh.log")
            self._notify(progress, 15, "blockMesh finished", None)
            if mesh_mode == "snappy":
                run_stage(
                    "snappyHexMesh",
                    ["snappyHexMesh", "-overwrite", "-case", str(case_dir)],
                    stage_name="mesh",
                    log_file="snappyHexMesh.log",
                )
                self._notify(progress, 25, "snappyHexMesh finished", None)

            check_mesh_out = run_stage(
                "checkMesh",
                ["checkMesh", "-case", str(case_dir)],
                stage_name="mesh",
                log_file="checkMesh.log",
            )
            validate_check_mesh_log(check_mesh_out)

            topo_set_out = run_stage(
                "topoSet",
                ["topoSet", "-case", str(case_dir)],
                stage_name="mesh",
                log_file="topoSet.log",
            )
            validate_topo_set_log(topo_set_out, request)
            self._notify(progress, 35, "Mesh quality and cellZones validated", None)

            if parallel and mpi_ranks > 1:
                run_stage(
                    "decomposePar",
                    ["decomposePar", "-force", "-case", str(case_dir)],
                    stage_name="mesh",
                    log_file="decomposePar.log",
                )
                mpi_cmd = ["mpirun"]
                if os.getuid() == 0:
                    mpi_cmd.append("--allow-run-as-root")
                extra_args = os.getenv("RIGSTUDIO_OPENFOAM_MPI_ARGS", "").strip()
                if extra_args:
                    mpi_cmd.extend(shlex.split(extra_args))
                mpi_cmd.extend(["-np", str(mpi_ranks), "buoyantSimpleFoam", "-parallel", "-case", str(case_dir)])
                run_stage("buoyantSimpleFoam", mpi_cmd, stage_name="solver")
                run_stage(
                    "reconstructPar",
                    ["reconstructPar", "-latestTime", "-case", str(case_dir)],
                    stage_name="solver",
                    log_file="reconstructPar.log",
                )
            else:
                run_stage(
                    "buoyantSimpleFoam",
                    ["buoyantSimpleFoam", "-case", str(case_dir)],
                    stage_name="solver",
                )
            self._notify(progress, 90, "buoyantSimpleFoam finished", None)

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
        t_max_history: deque[tuple[int, float]] = deque(maxlen=20)
        latest_t_max_c: float | None = None
        latest_delta_t: float | None = None
        pattern = re.compile(
            r"Solving for ([A-Za-z0-9_]+), Initial residual = [^,]+, Final residual = ([0-9.eE+-]+|nan|inf)",
            re.IGNORECASE,
        )
        minmax_pattern = re.compile(
            r"\b(min|max)\(T\)\s*=\s*([+-]?[0-9.eE+-]+|nan|inf)",
            re.IGNORECASE,
        )
        timeout_s = openfoam_timeout_seconds()
        try:
            assert process.stdout is not None
            for line in process.stdout:
                lines.append(line)
                is_fpe_banner = "trapFpe" in line or "trapping enabled" in line
                if ("Floating point exception" in line and not is_fpe_banner) or (step > 0 and "FOAM FATAL" in line):
                    diverged = True
                time_match = re.search(r"^Time = (\d+)", line.strip())
                if time_match:
                    step = int(time_match.group(1))
                minmax_match = minmax_pattern.search(line)
                if minmax_match:
                    kind, raw_temp = minmax_match.groups()
                    try:
                        temp_k = float(raw_temp)
                    except ValueError:
                        temp_k = float("nan")
                    if not math.isfinite(temp_k) or temp_k > 2000.0 or temp_k < 150.0:
                        diverged = True
                        process.kill()
                        break
                    if kind.lower() == "max":
                        latest_t_max_c = temp_k - 273.15
                        if t_max_history:
                            latest_delta_t = abs(temp_k - t_max_history[0][1])
                        t_max_history.append((step, temp_k))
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
                        status_msg = f"OpenFOAM iteration {step}"
                        if latest_t_max_c is not None:
                            status_msg += f" (Tmax {latest_t_max_c:.1f}°C"
                            if latest_delta_t is not None:
                                status_msg += f", ΔT {latest_delta_t:.2f}°C"
                            status_msg += ")"
                        self._notify(progress, min(90, 45 + int(fraction * 45)), status_msg, point)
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
