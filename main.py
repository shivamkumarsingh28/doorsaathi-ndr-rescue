"""One process serves both: the Streamlit UI at / and the JSON API at /api."""
import streamlit as st
from fastapi import FastAPI
from starlette.routing import Mount

api = FastAPI()


@api.get("/health")
def health():
    return {"status": "ok"}


app = st.App("ui/app.py", routes=[Mount("/api", app=api)])
