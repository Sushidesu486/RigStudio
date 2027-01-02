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
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "https://rigstudio.shouss.top"


def fetch(base_url: str, path: str, method: str = "GET", payload: object | None = None, token: str | None = None) -> tuple[bytes, str]:
    body = None
    headers = {"Accept": "application/json, image/svg+xml"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = Request(base_url.rstrip("/") + path, data=body, headers=headers, method=method)
    with urlopen(request, timeout=30) as response:
        return response.read(), response.headers.get_content_type()


def load_design(path: str | None) -> object:
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    if not sys.stdin.isatty():
        return json.load(sys.stdin)
    raise SystemExit("preview expects --file design.json or JSON on stdin")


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

    capabilities = subparsers.add_parser("capabilities", help="show the agent API contract")
    current = subparsers.add_parser("current", help="return the current design snapshot")
    inspect = subparsers.add_parser("inspect", help="print a compact current snapshot summary")
    assembly = subparsers.add_parser("assembly", help="run SMLib assembly validation for current or proposed design")
    assembly.add_argument("--file", help="optional JSON design file; omit to check current design")
    for command_parser in (capabilities, current, inspect, assembly):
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
        if args.command == "capabilities":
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
                design = load_design(args.file)
                data, _ = fetch(args.base_url, "/api/agent/assembly", "POST", design, token=token)
            else:
                data, _ = fetch(args.base_url, "/api/agent/current/assembly", token=token)
            print_json(data, pretty)
        elif args.command == "render":
            data, media_type = fetch(args.base_url, "/api/agent/current/render.svg", token=token)
            if media_type != "image/svg+xml":
                raise SystemExit(f"unexpected render media type: {media_type}")
            Path(args.output).write_bytes(data)
            print(f"wrote {args.output} ({len(data)} bytes)")
        elif args.command == "preview":
            design = load_design(args.file)
            data, _ = fetch(args.base_url, "/api/agent/preview", "POST", design, token=token)
            print_json(data, pretty)
            if args.render:
                rendered, media_type = fetch(args.base_url, "/api/agent/render.svg", "POST", design, token=token)
                if media_type != "image/svg+xml":
                    raise SystemExit(f"unexpected render media type: {media_type}")
                Path(args.render).write_bytes(rendered)
                print(f"wrote {args.render} ({len(rendered)} bytes)", file=sys.stderr)
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        print(f"rigstudio-agent: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
