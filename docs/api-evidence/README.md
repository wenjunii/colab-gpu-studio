# API validation outputs

Generated OpenAPI snapshots and validation JSON are ignored by Git and may be cleaned up after review. Historical artifacts remain available in the [pinned upstream snapshot](https://github.com/TizenryA/colab-gpu-studio/tree/761f6bb2086ff852e078c37ca8e3e18aee4237d2/docs/api-evidence).

The retained `docs/examples/verify_api_docs.py` checks the legacy documentation baseline identified in that script. It is not a current-version acceptance gate. For a running server's current schema, use its `/openapi.json` endpoint when enabled. See [the API guide](../API调用文档.md) for the historical baseline and validation boundaries.
