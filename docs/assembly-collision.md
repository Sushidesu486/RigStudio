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
The worker currently runs CPython 3.13, while NVIDIA's published wheel targets
CPython 3.12, so the live worker reports `analytic-aabb` and uses the exact
axis-aligned solid kernel for this parametric layout. Setting
`THERMOITX_COLLISION_KERNEL=smlib` activates the SMLib adapter automatically
when a compatible `usd_brep` installation is present. The report records the
active kernel for every agent and browser check.

The adapter is intentionally isolated in `cfd_engine/assembly_validation.py`.
When the worker moves to a supported CPython 3.12 image, install the official
package with `pip install usd-brep`, restart `thermoitx-api.service`, and the
same API contract will use BRep boolean intersections without changing the
frontend or CFD geometry.
