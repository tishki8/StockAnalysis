"""ASGI entry point used by Vercel.

Vercel looks for a variable named `app` in app.py. This wraps the Streamlit
script as a standard ASGI web application. To try it locally:

    uvicorn app:app
"""

from pathlib import Path

from streamlit.starlette import App

app = App(Path(__file__).resolve().parent / "streamlit_app.py")
