"""Cognee persistence probe for the Luxor sandbox (no LLM key needed: add + list only, no cognify).

Run from ~/app in the sandbox (Cognee reads ~/app/.env, which the deploy points at ~/state/cognee):
  ~/venv/bin/python deploy/cognee_persistence_check.py write   # process 1: add a sample text
  ~/venv/bin/python deploy/cognee_persistence_check.py read    # process 2 (after restart/redeploy): still there?
Exit 0 when the probe dataset is present.
"""

import asyncio
import os
import sys

import cognee

DATASET = "deploy_persistence_probe"


async def main(mode: str) -> int:
    if mode == "write":
        await cognee.add("Luxor deploy probe: the cognee data dir must survive restarts.", dataset_name=DATASET)
    names = [d.name for d in await cognee.datasets.list_datasets()]
    ok = DATASET in names
    print(f"pid={os.getpid()} mode={mode} system_root={os.environ.get('SYSTEM_ROOT_DIRECTORY')} "
          f"datasets={names} probe_present={ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "read")))
