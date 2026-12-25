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
    # WHY worker here, never in a Streamlit script: scripts rerun on every click,
    # which would start one poller per click. Lifespan runs exactly once.
    async with api.router.lifespan_context(api):
        from core import store
        from core.config import get_settings
        from core.tenants import TenantRegistry
        from core.worker import Worker
        settings = get_settings()
        store.setup()
        registry = TenantRegistry(settings)
        tenant_id = registry.tenant_id(settings.tms_api_key) if settings.tms_api_key else "pilot"
        worker = Worker(store, registry, tenant_id, settings.tms_api_key,
                        cap=settings.auto_outreach_limit)
        worker.start()
        try:
            yield {"api": api, "worker": worker}
        finally:
            worker.stop()


app = st.App(
    Path(__file__).with_name("ui") / "app.py",
    routes=[Mount("/api", app=api)],
    lifespan=lifespan,
)

if __name__ == "__main__":
    app.run()
