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

The geometry and post-processing modules expose small interfaces that can be called from the API, a Celery worker, or tests. The worker is an adapter around either an OpenFOAM installation or the deterministic demo implementation selected through `THERMOITX_DEMO_MODE`.
