# ThermoITX architecture

```text
React + R3F dashboard
        │ JSON / polling
        ▼
FastAPI + Pydantic ────── Redis task state
        │                      ▲
        └──── Celery queue ────┘
                      │
              OpenFOAM worker
              geometry → mesh → solver → PyVista
```

The geometry and post-processing modules expose small interfaces that can be called from the API, a Celery worker, or tests. The production worker runs `blockMesh`, `snappyHexMesh`, `topoSet`, and `buoyantSimpleFoam` in the OpenFOAM v2412 container on a700. The `snappyHexMesh` stage refines around the fitted CPU and GPU glTF surfaces, while the shared box manifest keeps heat and fan source zones populated. The API streams solver iterations and residuals through the task store. Task records and requests are persisted below `THERMOITX_DATA_DIR/tasks`, and queued or running records are requeued during API startup. The deterministic implementation remains available through `THERMOITX_DEMO_MODE` for recovery and interface work.
