# Assembly collision checks

RigStudio validates the shared component manifest before a solve starts. The
same report is returned in `/api/agent/current`, available directly from
`GET /api/agent/current/assembly`, and included in `POST /api/agent/assembly`.

The validator treats the S300 Pro shell as an envelope, checks a 0.5 mm usable
clearance, and computes exact overlap volumes for every physical part pair.
Heat-source boxes are intentionally nested in their parent heatsinks. A
collision returns HTTP 422 from `/api/simulations`, so an invalid layout cannot
be sent to OpenFOAM accidentally.

The preferred adapter is NVIDIA SMLib through the `usd_brep` Python package.
The a700 worker now runs CPython 3.12 with `usd-brep 2.0.0`, and the live API
reports `nvidia-smlib`. Setting `THERMOITX_COLLISION_KERNEL=smlib` activates
the adapter. The report records the active kernel for every agent and browser
check.

The adapter is intentionally isolated in `cfd_engine/assembly_validation.py`.
The deployment uses `pip install usd-brep` inside the a700 `.venv312`
environment. The same API contract uses BRep boolean intersections without
changing the frontend or CFD geometry.
