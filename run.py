"""Start the demo: python run.py. Render sets RENDER and PORT by itself."""
import os

import uvicorn

if __name__ == "__main__":
    host = os.getenv("HOST") or ("0.0.0.0" if os.getenv("RENDER") else "127.0.0.1")
    uvicorn.run("app.main:create_app", factory=True, host=host, port=int(os.getenv("PORT", "8030")))
