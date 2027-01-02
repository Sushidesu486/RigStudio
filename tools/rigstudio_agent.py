#!/usr/bin/env python3
"""Small CLI bridge for the public RigStudio agent interface.

The command is intentionally dependency-free so an agent can call it from a
shell tool on a clean machine. It returns the same JSON and SVG payloads as the
HTTP API and keeps the public base URL configurable for staging deployments.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "https://rigstudio.shouss.top"


def fetch(
    base_url: str,
    path: str,
    method: str = "GET",
    payload: object | None = None,
    token: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[bytes, str]:
    body = None
    headers = {"Accept": "application/json, image/svg+xml"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = Request(base_url.rstrip("/") + path, data=body, headers=headers, method=method)
    with urlopen(request, timeout=30) as response:
        return response.read(), response.headers.get_content_type()


def load_design(path: str | None, command: str = "preview") -> object:
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    if not sys.stdin.isatty():
        return json.load(sys.stdin)
    raise SystemExit(f"{command} expects --file design.json or JSON on stdin")


def print_json(data: bytes, pretty: bool) -> None:
    value = json.loads(data)
    print(json.dumps(value, ensure_ascii=False, indent=2 if pretty else None))


def inspect_snapshot(data: bytes) -> None:
    snapshot = json.loads(data)
    geometry = snapshot.get("geometry", [])
    print(json.dumps({
        "snapshot_id": snapshot.get("snapshot_id"),
        "revision": snapshot.get("revision"),
        "envelope_mm": snapshot.get("coordinate_system", {}).get("envelope_mm"),
        "components": len(geometry),
        "component_names": [part.get("name") for part in geometry],
        "assets": [asset.get("name") for asset in snapshot.get("assets", [])],
        "fan_components": [part.get("name") for part in geometry if "fan" in part.get("name", "")],
        "camera": snapshot.get("view", {}).get("camera"),
        "render": snapshot.get("render"),
    }, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rigstudio-agent")
    parser.add_argument("--base-url", default=os.getenv("RIGSTUDIO_URL", DEFAULT_BASE_URL))
    parser.add_argument("--token", default=os.getenv("RIGSTUDIO_TOKEN", ""), help="Sentri bearer token (sat_...) for authenticated endpoints")
    parser.add_argument("--pretty", action="store_true", help="indent JSON output")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_pretty_option(command_parser: argparse.ArgumentParser) -> None:
        command_parser.add_argument("--pretty", action="store_true", dest="command_pretty", help="indent JSON output")

    health = subparsers.add_parser("health", help="check API, SMLib and OpenFOAM health status")
    capabilities = subparsers.add_parser("capabilities", help="show the agent API contract")
    current = subparsers.add_parser("current", help="return the current design snapshot")
    inspect = subparsers.add_parser("inspect", help="print a compact current snapshot summary")
    assembly = subparsers.add_parser("assembly", help="run SMLib assembly validation for current or proposed design")
    assembly.add_argument("--file", help="optional JSON design file; omit to check current design")

    apply_cmd = subparsers.add_parser("apply", help="persist a design to PUT /api/agent/current with optional optimistic locking")
    apply_cmd.add_argument("--file", help="JSON design file containing request and optional view")
    apply_cmd.add_argument("--expected-revision", type=int, default=None, help="expected current revision (sent as expected_revision and If-Match)")

    simulate = subparsers.add_parser("simulate", help="submit a thermal simulation via POST /api/simulations")
    simulate.add_argument("--file", help="optional JSON SimulationRequest (or AgentDesign); omit to simulate current design")
    simulate.add_argument("--wait", action="store_true", help="poll task status until succeeded or failed")
    simulate.add_argument("--poll-interval", type=float, default=2.0, help="polling interval in seconds when --wait is set")

    status_cmd = subparsers.add_parser("status", help="fetch simulation task status and residuals")
    status_cmd.add_argument("task_id", help="simulation task UUID")

    results_cmd = subparsers.add_parser("results", help="fetch completed simulation results")
    results_cmd.add_argument("task_id", help="simulation task UUID")

    for command_parser in (health, capabilities, current, inspect, assembly, apply_cmd, simulate, status_cmd, results_cmd):
        add_pretty_option(command_parser)

    render = subparsers.add_parser("render", help="download the current SVG render")
    render.add_argument("--output", "-o", default="scene.svg")
    preview = subparsers.add_parser("preview", help="validate and preview a proposed design")
    preview.add_argument("--file", help="JSON file containing request and view")
    preview.add_argument("--render", help="write the proposed SVG render to a file")
    add_pretty_option(preview)

    args = parser.parse_args(argv)
    pretty = args.pretty or getattr(args, "command_pretty", False)
    token = args.token or None
    try:
        if args.command == "health":
            data, _ = fetch(args.base_url, "/api/health", token=token)
            print_json(data, pretty)
        elif args.command == "capabilities":
            data, _ = fetch(args.base_url, "/api/agent/capabilities", token=token)
            print_json(data, pretty)
        elif args.command == "current":
            data, _ = fetch(args.base_url, "/api/agent/current", token=token)
            print_json(data, pretty)
        elif args.command == "inspect":
            data, _ = fetch(args.base_url, "/api/agent/current", token=token)
            inspect_snapshot(data)
        elif args.command == "assembly":
            if args.file:
                design = load_design(args.file, command="assembly")
                data, _ = fetch(args.base_url, "/api/agent/assembly", "POST", design, token=token)
            else:
                data, _ = fetch(args.base_url, "/api/agent/current/assembly", token=token)
            print_json(data, pretty)
        elif args.command == "apply":
            design = load_design(args.file, command="apply")
            extra_headers: dict[str, str] | None = None
            expected = args.expected_revision
            if expected is not None:
                if isinstance(design, dict):
                    design = dict(design)
                    design["expected_revision"] = expected
                extra_headers = {"If-Match": f'"{expected}"'}
            elif isinstance(design, dict) and design.get("expected_revision") is not None:
                extra_headers = {"If-Match": f'"{design["expected_revision"]}"'}
            data, _ = fetch(
                args.base_url,
                "/api/agent/current",
                "PUT",
                design,
                token=token,
                extra_headers=extra_headers,
            )
            print_json(data, pretty)
        elif args.command == "simulate":
            if args.file:
                loaded = load_design(args.file, command="simulate")
                if isinstance(loaded, dict) and "request" in loaded and "chassis" not in loaded:
                    sim_request = loaded["request"]
                else:
                    sim_request = loaded
            else:
                current_data, _ = fetch(args.base_url, "/api/agent/current", token=token)
                snapshot = json.loads(current_data)
                sim_request = snapshot.get("scheme")
                if not isinstance(sim_request, dict):
                    raise ValueError("GET /api/agent/current did not include a valid scheme")
            accepted_data, _ = fetch(args.base_url, "/api/simulations", "POST", sim_request, token=token)
            accepted = json.loads(accepted_data)
            task_id = accepted.get("task_id")
            if not args.wait:
                print_json(accepted_data, pretty)
                return 0
            if not task_id:
                raise ValueError("POST /api/simulations response missing task_id")
            print(f"submitted task_id={task_id}", file=sys.stderr)
            poll_interval = max(0.0, float(args.poll_interval))
            while True:
                status_data, _ = fetch(args.base_url, f"/api/tasks/{task_id}", token=token)
                status_payload = json.loads(status_data)
                state = status_payload.get("status")
                if state in {"succeeded", "failed"}:
                    print_json(status_data, pretty)
                    return 0 if state == "succeeded" else 1
                if poll_interval > 0:
                    time.sleep(poll_interval)
        elif args.command == "status":
            data, _ = fetch(args.base_url, f"/api/tasks/{args.task_id}", token=token)
            print_json(data, pretty)
        elif args.command == "results":
            data, _ = fetch(args.base_url, f"/api/tasks/{args.task_id}/results", token=token)
            print_json(data, pretty)
        elif args.command == "render":
            data, media_type = fetch(args.base_url, "/api/agent/current/render.svg", token=token)
            if media_type != "image/svg+xml":
                raise SystemExit(f"unexpected render media type: {media_type}")
            Path(args.output).write_bytes(data)
            print(f"wrote {args.output} ({len(data)} bytes)")
        elif args.command == "preview":
            design = load_design(args.file, command="preview")
            data, _ = fetch(args.base_url, "/api/agent/preview", "POST", design, token=token)
            print_json(data, pretty)
            if args.render:
                rendered, media_type = fetch(args.base_url, "/api/agent/render.svg", "POST", design, token=token)
                if media_type != "image/svg+xml":
                    raise SystemExit(f"unexpected render media type: {media_type}")
                Path(args.render).write_bytes(rendered)
                print(f"wrote {args.render} ({len(rendered)} bytes)", file=sys.stderr)
    except HTTPError as exc:
        body_text = ""
        try:
            body_text = exc.read().decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        detail = f" {body_text}" if body_text else ""
        print(f"rigstudio-agent: {exc}{detail}", file=sys.stderr)
        return 1
    except (URLError, TimeoutError, ValueError) as exc:
        print(f"rigstudio-agent: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
