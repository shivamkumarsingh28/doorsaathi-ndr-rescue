"""JSON API mounted at /api. WHY: test hooks, webhook and health live here."""

from fastapi import FastAPI

api = FastAPI(title="DoorSaathi API")


@api.get("/health")
def health() -> dict:
    return {"status": "ok"}
