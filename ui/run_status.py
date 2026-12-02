"""Refresh a view once the work that it is displaying finishes."""

import streamlit as st

from ui.api_client import api


def watch_runs(path: str, runs: list[dict], message: str, *, reset_key: str | None = None) -> bool:
    active = {run["id"] for run in runs if run["status"] in {"queued", "running"}}
    if not active:
        return False

    @st.fragment(run_every=3)
    def show_progress() -> None:
        current = api("GET", path)
        if not active.issubset(run["id"] for run in current if run["status"] in {"queued", "running"}):
            if reset_key is not None:
                st.session_state.pop(reset_key, None)
            st.rerun()
        st.info(message)

    show_progress()
    return True
