"""Small HTTP client shared by Streamlit pages."""

import os
from pathlib import Path
from typing import Any

import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


class ApiError(RuntimeError):
    pass


def request(method: str, path: str, payload: dict | None = None, *, files: dict | None = None,
            form: dict | None = None, binary: bool = False) -> Any:
    base = os.getenv("SIGNAL_STACK_API_URL", "http://127.0.0.1:8000").rstrip("/")
    try:
        with requests.request(method, base + path, json=payload, files=files, data=form, timeout=(4, 200),
                              allow_redirects=False) as response:
            if response.ok and binary:
                return response.content
            data = response.json()
            if response.ok:
                return data
            detail = data.get("detail", f"API returned HTTP {response.status_code}.")
            if isinstance(detail, list):
                detail = " ".join(f"{'.'.join(map(str, item['loc'][1:]))}: {item['msg']}" for item in detail)
            raise ApiError(str(detail))
    except ValueError as error:
        raise ApiError("The Signal Stack API returned an unreadable response.") from error
    except requests.RequestException as error:
        raise ApiError("Could not reach the Signal Stack API. Check that FastAPI is running.") from error


def api(method: str, path: str, payload: dict | None = None, **kwargs: Any) -> Any:
    try:
        return request(method, path, payload, **kwargs)
    except ApiError as error:
        st.error(str(error))
        st.stop()


def current_company() -> dict:
    company = st.session_state.get("active_company")
    if company is None:
        st.info("Create a company on the Setup page first.")
        st.page_link("views/setup.py", label="Go to Setup")
        st.stop()
    return company
