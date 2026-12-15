import os

# orjson 3.13.0, pulled in by cognee 1.6.13 -> dlt 1.30.0, has unpatched advisories
# PYSEC-2026-4403..4406. dlt chooses its JSON backend once, when it is first
# imported, from DLT_USE_JSON. The package sets it here, before any market module
# can import cognee or dlt, and overrides any inherited value on purpose, so dlt
# parses and serializes with simplejson, never orjson. (orjson itself is still
# imported: dlt's filesystem destination imports it unconditionally, and
# fastapi.responses imports it for ORJSONResponse. The README's "Dependency
# advisories" section explains why neither path is reached.)
DLT_JSON_BACKEND = "simplejson"
os.environ["DLT_USE_JSON"] = DLT_JSON_BACKEND
