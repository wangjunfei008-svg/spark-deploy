"""FastAPI application entry point with bundled static frontend serving."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from spark_deploy.api.routes import router as api_router


def _find_frontend_dist() -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[3] / "frontend" / "dist",
        here.parent / "static",
        Path.cwd() / "frontend" / "dist",
    ]
    for path in candidates:
        if path.exists() and (path / "index.html").exists():
            return path
    return None


def create_app() -> FastAPI:
    app = FastAPI(
        title="SparkDeploy · NVIDIA DGX Spark High-Performance Control Plane",
        version="0.1.0",
        description="Hardware-aware deployment, UMA safety guard, silent-failure diagnostics, and tiered backup suite for DGX Spark.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router)

    dist_dir = _find_frontend_dist()
    if dist_dir is not None:
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        index_file = dist_dir / "index.html"

        @app.get("/", include_in_schema=False)
        def serve_root() -> FileResponse:
            return FileResponse(index_file)

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            candidate = dist_dir / full_path
            if candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(index_file)
    else:

        @app.get("/", include_in_schema=False)
        def serve_fallback() -> HTMLResponse:
            return HTMLResponse(
                "<h1>SparkDeploy Backend Running</h1><p>Frontend bundle not built yet. Visit <a href='/docs'>/docs</a>.</p>"
            )

    return app


app = create_app()
