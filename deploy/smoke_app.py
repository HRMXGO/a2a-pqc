"""Deploy smoke app: a FastAPI /health endpoint that proves the Luxor public URL path.

Used by deploy/luxor_deploy.sh when no APP_MODULE or START_CMD is set (the real app is not built yet).
Not app code: it only reports what the deploy needs to see.
"""

import os
import platform

from fastapi import FastAPI

app = FastAPI(title="a2a-pqc deploy smoke")


@app.get("/health")
def health() -> dict:
    state = os.environ.get("SYSTEM_ROOT_DIRECTORY", "")
    return {
        "status": "ok",
        "app": "deploy-smoke",
        "python": platform.python_version(),
        "cognee_system_dir": state,
        "cognee_system_dir_exists": bool(state) and os.path.isdir(state),
    }
