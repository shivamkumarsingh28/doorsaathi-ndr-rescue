from fastapi import FastAPI

app = FastAPI(title="Doorsaathi NDR Rescue")


@app.get("/health")
def health() -> dict:
    # WHY: deploy target needs a cheap liveness probe for Phase 6.
    return {"status": "ok"}
