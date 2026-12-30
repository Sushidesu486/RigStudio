# OpenFOAM base case contract

`CaseGenerator` materializes a case from this contract at runtime. The generated case always includes `0/`, `constant/`, `constant/triSurface/`, and `system/` with the fields needed by `buoyantSimpleFoam`. Keeping this directory in the repository makes the expected OpenFOAM surface explicit while allowing the generator to inject dimensions, sources, and fan curves per request.
