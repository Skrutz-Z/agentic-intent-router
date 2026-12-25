"""HTTP API (FastAPI). Install with ``pip install -e ".[api]"`` and run ``intent-router serve``.

POST /messages                     route a message
GET  /approvals?status=pending     list approvals
POST /approvals/{id}/decision      approve or reject
GET  /audit/verify                 check the audit chain
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .router import Router


class MessageIn(BaseModel):
    user: str = Field(..., examples=["you@example.com"])
    text: str = Field(..., examples=["I forgot my VPN password"])
    session_id: str | None = None


class DecisionIn(BaseModel):
    approver: str
    approve: bool
    note: str = ""


def create_app(router: Router | None = None) -> FastAPI:
    router = router or Router.default()
    app = FastAPI(title="agentic-intent-router", version="0.1.0")

    @app.post("/messages")
    def post_message(m: MessageIn) -> dict:
        return router.handle(m.text, m.user, m.session_id).to_dict()

    @app.get("/approvals")
    def list_approvals(status: str | None = "pending") -> list[dict]:
        return [a.__dict__ for a in router.approvals.list(None if status == "all" else status)]

    @app.post("/approvals/{approval_id}/decision")
    def decide(approval_id: int, d: DecisionIn) -> dict:
        try:
            return router.decide_approval(approval_id, d.approver, d.approve, d.note).to_dict()
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        except PermissionError as e:
            raise HTTPException(403, str(e)) from e
        except ValueError as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/audit/verify")
    def verify() -> dict:
        ok, bad = router.audit.verify()
        return {"intact": ok, "first_bad_record": bad, "records": len(router.audit.records)}

    return app
