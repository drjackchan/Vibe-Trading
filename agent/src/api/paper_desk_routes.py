"""HTTP routes for the local paper-desk monitor."""

from fastapi import Depends, FastAPI

from src.api.security import require_auth, require_settings_write_auth
from src.paper_desk.engine import desk_snapshot, pause_desk, resume_desk, start_desk


def register_paper_desk_routes(app: FastAPI) -> None:
    """Register paper-desk read and pause routes."""

    @app.get("/api/paper-desk", dependencies=[Depends(require_auth)])
    def paper_desk_overview():
        start_desk()
        return desk_snapshot()

    @app.post("/api/paper-desk/pause", dependencies=[Depends(require_settings_write_auth)])
    def paper_desk_pause():
        return pause_desk()

    @app.post("/api/paper-desk/resume", dependencies=[Depends(require_settings_write_auth)])
    def paper_desk_resume():
        return resume_desk()
