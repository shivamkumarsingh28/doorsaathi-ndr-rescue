"""Single web service: Streamlit at /, JSON API at /api.

WHY: Render runs ONE web service; st.App owns / and FastAPI mounts at /api.
Run: uvicorn main:app --host 0.0.0.0 --port $PORT
"""

from contextlib import asynccontextmanager
from pathlib import Path

import streamlit as st
from starlette.routing import Mount

from api.routes import api


@asynccontextmanager
async def lifespan(app: "st.App"):  # type: ignore[name-defined]
    # WHY: mounted sub-app lifespans do NOT run on their own; enter them here.
    async with api.router.lifespan_context(api):
        yield {"api": api}


app = st.App(
    Path(__file__).with_name("ui") / "app.py",
    routes=[Mount("/api", app=api)],
    lifespan=lifespan,
)

if __name__ == "__main__":
    app.run()
