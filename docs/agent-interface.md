# RigStudio agent interface

The public agent seam is under `/api/agent`. It lets an agent inspect the
active browser design without opening Computer Use.

## Built-in command bridge

The repository includes a dependency-free command wrapper for shell-based
agents.

```bash
python3 tools/rigstudio_agent.py inspect
python3 tools/rigstudio_agent.py current --pretty
python3 tools/rigstudio_agent.py render --output scene.svg
```

Set `RIGSTUDIO_URL` to point the same commands at a staging server.
The command wrapper never opens, controls or redirects a local browser.

The browser is only needed for a human visual acceptance pass. Agent workflows
can stay browserless by calling the CLI or the HTTPS endpoints directly.

## Read the current design

```bash
curl -s https://rigstudio.shouss.top/api/agent/current
curl -s https://rigstudio.shouss.top/api/agent/current/render.svg -o scene.svg
```

The JSON response contains the validated `SimulationRequest`, the millimetre
coordinate frame, every geometry component, the glTF resources, S300 Pro
compatibility constraints, camera framing and the render URL. The SVG is a
deterministic isometric technical render generated from the same manifest used
by the CFD case generator. Its `<metadata>` element contains the exact geometry
records used for the drawing.

## Inspect a proposed design

Send a complete design to `/api/agent/preview` with this shape:

```json
{
  "request": { "chassis": {}, "thermal": {}, "hardware": {}, "max_steps": 800, "refinement_level": 2 },
  "view": { "mode": "layout", "clip": 0, "azimuth_deg": 38, "elevation_deg": 28, "zoom": 1 }
}
```

The response returns the same context shape. `POST /api/agent/render.svg` with
the same body returns the SVG directly.

## Browser synchronization

The frontend debounces updates to `PUT /api/agent/current` whenever the plan,
view mode or clip position changes. A page refresh therefore leaves a current
design context for an agent to inspect. The update is intentionally best
effort, so a temporary API outage never blocks the interactive layout editor.

## Coordinate and asset rules

- Design coordinates use millimetres and start at the case lower-front-left corner.
- `x` runs front to rear, `y` runs from the motherboard side toward the GPU side, and `z` runs bottom to top.
- Field coordinates used by OpenFOAM remain metres.
- Asset URLs are public `/models/*.glb` resources authored in Blender metre units.
- `assets[].rotation_quat_xyzw` records the applied Blender-to-case rotation. The motherboard remains in the shared X/Z plane, the GPU is flipped so its bracket is at the rear X=max face, CPU and PSU use the quarter-turn needed by their Y-up exports, and the panel fans are authored directly in the case plane.
- `constraints.interfaces` records the front I/O, rear motherboard shield, GPU two-slot bracket, and SFX-L IEC inlet planes. Geometry positions in the response are the final physical placements.
