from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from house_swipe import store
from house_swipe.models import Profile

STATIC = Path(__file__).parent / "static"
S3_STATUSES = ("to_call", "called", "visit_planned", "visited", "offer", "dropped")
S1_MOVES = {
    "accept": (("S2", "active"), "s1_accept"),
    "reject": (("S1", "rejected"), "s1_reject"),
}
S2_MOVES = {
    "promote": (("S3", "to_call"), "s2_promote"),
    "drop": (("S2", "dropped"), "s2_drop"),
}


class S1Decision(BaseModel):
    actor: str
    decision: Literal["accept", "reject"]
    reason: str = ""
    comment: str = ""


class Undo(BaseModel):
    actor: str


class S2Decision(BaseModel):
    actor: str
    decision: Literal["promote", "drop"]
    reason: str = ""


class StageEdit(BaseModel):
    actor: str
    notes: str | None = None
    contact: str | None = None
    visit_date: str | None = None
    status: Literal[S3_STATUSES] | None = None


def create_app(db_path: Path, profile: Profile, photos_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="house-swipe")

    @contextmanager
    def database() -> Iterator:
        conn = store.connect(db_path)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def move(
        listing_id: str,
        source: tuple,
        target_action: tuple,
        actor: str,
        reason: str,
        comment: str = "",
    ):
        target, action = target_action
        with database() as conn:
            if not store.transition_with_copies(
                conn, listing_id, source, target, actor, action, reason, comment
            ):
                raise HTTPException(409, "listing is not in the expected stage")
        return {"ok": True, "stage": target[0], "status": target[1]}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/manifest.webmanifest")
    def manifest() -> FileResponse:
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js")
    def service_worker() -> FileResponse:
        return FileResponse(
            STATIC / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"}
        )

    @app.get("/static/{name}")
    def static_file(name: str) -> FileResponse:
        path = (STATIC / name).resolve()
        if STATIC.resolve() not in path.parents or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    @app.get("/photos/{folder}/{name}")
    def photo(folder: str, name: str) -> FileResponse:
        base = (photos_dir or Path("data/private/photos")).resolve()
        path = (base / folder / name).resolve()
        if base not in path.parents or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path)

    @app.get("/api/config")
    def config() -> dict:
        return {"swipers": profile.swipers, "s3_statuses": S3_STATUSES}

    @app.get("/api/s1")
    def s1(limit: int = 30) -> dict:
        with database() as conn:
            return {"items": store.s1_queue(conn, profile.llm_gate, min(limit, 100))}

    @app.post("/api/s1/{listing_id}")
    def s1_decide(listing_id: str, body: S1Decision) -> dict:
        return move(
            listing_id,
            ("S1", ("pending",)),
            S1_MOVES[body.decision],
            body.actor,
            body.reason,
            body.comment,
        )

    @app.post("/api/s1/{listing_id}/undo")
    def s1_undo(listing_id: str, body: Undo) -> dict:
        with database() as conn:
            if not store.undo_s1(conn, listing_id, body.actor):
                raise HTTPException(409, "nothing to undo")
        return {"ok": True}

    @app.get("/api/s2")
    def s2() -> dict:
        with database() as conn:
            return {"items": store.stage_items(conn, "S2", ("active",))}

    @app.post("/api/s2/{listing_id}")
    def s2_decide(listing_id: str, body: S2Decision) -> dict:
        return move(
            listing_id, ("S2", ("active",)), S2_MOVES[body.decision], body.actor, body.reason
        )

    @app.get("/api/s3")
    def s3() -> dict:
        with database() as conn:
            return {"items": store.stage_items(conn, "S3", S3_STATUSES)}

    @app.post("/api/edit/{listing_id}")
    def edit(listing_id: str, body: StageEdit) -> dict:
        fields = body.model_dump(exclude_none=True, exclude={"actor", "status"})
        with database() as conn:
            if fields:
                store.update_stage_fields(conn, listing_id, body.actor, fields)
            if body.status:
                store.transition(
                    conn,
                    listing_id,
                    ("S3", S3_STATUSES),
                    ("S3", body.status),
                    body.actor,
                    "s3_status",
                    "",
                )
        return {"ok": True}

    return app
