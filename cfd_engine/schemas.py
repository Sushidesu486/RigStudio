"""Validated inputs shared by the HTTP layer and the CFD engine."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Vec3(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: float
    y: float
    z: float


class FanConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rpm: int = Field(default=1600, ge=800, le=2200)
    direction: Literal["exhaust", "intake"] = "exhaust"
    enabled: bool = True


class ChassisConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset: str = "Shiny Snake S300 Pro (top dual exhaust)"
    length_mm: float = Field(default=310, ge=220, le=450)
    width_mm: float = Field(default=134, ge=90, le=250)
    height_mm: float = Field(default=205, ge=130, le=320)
    side_panel_open_area: float = Field(default=0.42, ge=0.0, le=0.9)
    cpu_duct: bool = True


class ThermalConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cpu_watts: float = Field(default=85, ge=45, le=120)
    gpu_watts: float = Field(default=160, ge=150, le=320)
    psu_watts: float = Field(default=45, ge=0, le=150)
    ambient_c: float = Field(default=25, ge=-20, le=60)


class HardwareConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cpu_name: str = "AXP90-X53"
    gpu_name: str = "Palit GeForce RTX 4060 Ti Dual OC 8GB"
    gpu_length_mm: float = Field(default=249.9, ge=200, le=350)
    gpu_width_mm: float = Field(default=123.5, ge=80, le=160)
    gpu_height_mm: float = Field(default=40.1, ge=30, le=80)
    psu_name: str = "SFX-L 600W"
    psu_length_mm: float = Field(default=125, ge=80, le=160)
    psu_width_mm: float = Field(default=100, ge=70, le=130)
    psu_height_mm: float = Field(default=63, ge=40, le=80)
    # Positions are lower-front-left coordinates in the case frame.  The
    # motherboard and GPU are vertical in the sandwich layout, so their
    # physical footprints are (length, thickness, height).
    cpu_position_mm: Vec3 = Field(default_factory=lambda: Vec3(x=155, y=10, z=78))
    # Rear-anchored so the 249.9 mm Palit RTX 4060 Ti bracket seats at X=308 mm
    # flush with the S300 Pro rear expansion slot (X=310 mm).
    gpu_position_mm: Vec3 = Field(default_factory=lambda: Vec3(x=58.1, y=70, z=35))
    # The SFX-L unit sits in the forward bay.  Keeping it below the GPU lane
    # leaves a real two-millimetre board-side gap and prevents a solid overlap.
    psu_position_mm: Vec3 = Field(default_factory=lambda: Vec3(x=5, y=2, z=85))
    cpu_fan_rpm: int = Field(default=1800, ge=800, le=3000)
    top_fans: list[FanConfig] = Field(default_factory=lambda: [FanConfig(), FanConfig()])
    bottom_fans: list[FanConfig] = Field(default_factory=lambda: [FanConfig(rpm=1200, direction="intake")])

    @field_validator("top_fans")
    @classmethod
    def exactly_two_case_fans(cls, value: list[FanConfig]) -> list[FanConfig]:
        if len(value) != 2:
            raise ValueError("S300 Pro has exactly two top fan positions")
        return value

    @field_validator("bottom_fans")
    @classmethod
    def exactly_one_bottom_fan(cls, value: list[FanConfig]) -> list[FanConfig]:
        if len(value) != 1:
            raise ValueError("S300 Pro has exactly one bottom 92 mm fan position")
        return value


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chassis: ChassisConfig = Field(default_factory=ChassisConfig)
    thermal: ThermalConfig = Field(default_factory=ThermalConfig)
    hardware: HardwareConfig = Field(default_factory=HardwareConfig)
    max_steps: int = Field(default=5000, ge=20, le=10000)
    refinement_level: int = Field(default=2, ge=1, le=4)
    convergence_profile: Literal["standard", "high"] = "standard"


class TaskAccepted(BaseModel):
    task_id: str
    status: Literal["queued"] = "queued"


class ResidualPoint(BaseModel):
    step: int
    continuity: float
    temperature: float
    velocity: float


class SimulationSummary(BaseModel):
    cpu_avg_c: float
    cpu_max_c: float
    gpu_avg_c: float
    gpu_max_c: float
    enclosure_avg_c: float
    mean_speed_mps: float
    solver: str
    result_kind: Literal["openfoam_real", "synthetic_demo"] = "openfoam_real"
    case_dir: str
    mesh_mode: str | None = None
    mesh_cells: int | None = None
    mpi_ranks: int | None = None
    iterations: int | None = None
    converged: bool | None = None
    mass_balance_err: float | None = None
    energy_balance_err: float | None = None
    temperature_unit: Literal["C"] = "C"
    speed_unit: Literal["m/s"] = "m/s"


class IsoSurfacePayload(BaseModel):
    level_c: float
    vertices: list[list[float]]
    units: Literal["m"] = "m"


class StreamlinePayload(BaseModel):
    lines: list[list[list[float]]]
    temperature_range_c: list[float]
    isosurfaces: list[IsoSurfacePayload] = Field(default_factory=list)
    units: Literal["m"] = "m"


class SimulationResult(BaseModel):
    summary: SimulationSummary
    streamlines: StreamlinePayload


class TaskStatus(BaseModel):
    task_id: str
    status: Literal["queued", "running", "succeeded", "failed"]
    progress: int = 0
    message: str = "Queued"
    stage: str | None = None
    residuals: list[ResidualPoint] = Field(default_factory=list)
    result: SimulationResult | None = None
    error: str | None = None
