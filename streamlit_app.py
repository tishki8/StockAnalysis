"""Entry point for the hosted (deployed) dashboard.

A free host such as Streamlit Community Cloud runs only a web app: there is no
cron job, and files like the SQLite database are lost when the app restarts. So
this app runs the pipeline itself before showing the dashboard.

Locally, keep using `python pipeline.py` and `streamlit run dashboard.py`.
"""

import logging

import streamlit as st

import config
import dashboard
from load import get_engine
from pipeline import run_pipeline

logger = logging.getLogger("streamlit_app")


@st.cache_resource(ttl=config.HOSTED_REFRESH_SECONDS,
                   show_spinner="Fetching the latest stock data...")
def refresh_data() -> None:
    """Run the pipeline at most once per refresh period, shared by all visitors.

    The first run backfills a year of data; later runs only add new days.

    Raises:
        RuntimeError: If any ticker failed. Streamlit does not cache a failed
            call, so the next visit tries again.
    """
    engine = get_engine()
    try:
        succeeded = run_pipeline(engine)
    finally:
        engine.dispose()
        dashboard.load_prices.clear()  # show newly loaded rows straight away
    if not succeeded:
        raise RuntimeError("some stocks could not be fetched")


def main() -> None:
    """Refresh the data, then show the dashboard."""
    try:
        refresh_data()
    except Exception as error:
        # Still show whatever is already stored.
        logger.exception("Data refresh failed")
        st.warning(f"Could not refresh the data, so it may be out of date: {error}")
    dashboard.main()


if __name__ == "__main__":
    main()
