"""One-command local launcher for KisanVaani Gateway (with in-process or multi-port services)."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("IN_PROCESS_SERVICES", "1")
os.environ.setdefault("PYTHONPATH", str(ROOT))

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"KisanVaani running at http://127.0.0.1:{port} (fixed clock: 2026-12-01T21:30:00+05:30)")
    uvicorn.run("services.gateway.main:app", host="0.0.0.0", port=port, reload=False)
