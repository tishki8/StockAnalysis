"""Streamlit dashboard for the loaded stock data.

Run with:
    streamlit run dashboard.py

The dashboard only reads from the database; it never changes it.
"""

import altair as alt
import pandas as pd
import streamlit as st
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

import config
from load import get_engine

# Colour-blind safe colours, readable on light and dark backgrounds.
PRICE_SERIES = {
    "close": ("Close", "#2a78d6"),
    "ma_7": (f"{config.SHORT_MA_WINDOW}-day average", "#eb6834"),
    "ma_30": (f"{config.LONG_MA_WINDOW}-day average", "#1baf7a"),
}
UP_COLOUR = "#2a78d6"
DOWN_COLOUR = "#e34948"

PRICES_QUERY = text("""
    SELECT p.*, s.company_name, s.sector
    FROM daily_prices AS p
    JOIN stocks AS s ON s.ticker = p.ticker
    ORDER BY p.ticker, p.date
""")


@st.cache_data(ttl=config.DASHBOARD_CACHE_SECONDS)
def load_prices() -> pd.DataFrame:
    """Read all prices with company details.

    The data is tiny (about 250 rows per stock per year), so reading it all once
    and filtering in pandas is the simplest approach.
    """
    with get_engine().connect() as conn:
        df = pd.read_sql(PRICES_QUERY, conn)
    df["date"] = pd.to_datetime(df["date"])
    return df


def top_movers(prices: pd.DataFrame, count: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (gainers, losers) on the latest date in the data.

    Only stocks that rose appear as gainers and only stocks that fell as losers,
    so either table can have fewer than `count` rows.
    """
    latest = prices[prices["date"] == prices["date"].max()]
    gainers = latest[latest["daily_return_pct"] > 0].nlargest(count, "daily_return_pct")
    losers = latest[latest["daily_return_pct"] < 0].nsmallest(count, "daily_return_pct")
    return gainers, losers


def price_chart(stock: pd.DataFrame) -> alt.Chart:
    """Line chart of closing price with both moving averages."""
    labels = {column: label for column, (label, _) in PRICE_SERIES.items()}
    # Altair wants "long" data: one row per (date, series).
    long = stock.melt("date", list(labels), var_name="series", value_name="price")
    long["series"] = long["series"].map(labels)
    colour = alt.Color(
        "series:N",
        title=None,
        scale=alt.Scale(
            domain=list(labels.values()),
            range=[colour for _, colour in PRICE_SERIES.values()],
        ),
        legend=alt.Legend(orient="top"),
    )
    return (
        alt.Chart(long.dropna())
        .mark_line(strokeWidth=2)
        .encode(
            x=alt.X("date:T", title=None),
            # zero=False: start the axis near the data so movements are visible.
            y=alt.Y("price:Q", title="Price (₹)", scale=alt.Scale(zero=False)),
            color=colour,
            tooltip=[
                alt.Tooltip("date:T", title="Date"),
                alt.Tooltip("series:N", title="Series"),
                alt.Tooltip("price:Q", title="Price (₹)", format=",.2f"),
            ],
        )
        .interactive(bind_y=False)
    )


def returns_chart(stock: pd.DataFrame) -> alt.Chart:
    """Bar chart of daily returns, coloured by direction."""
    return (
        alt.Chart(stock.dropna(subset=["daily_return_pct"]))
        .mark_bar()
        .encode(
            x=alt.X("date:T", title=None),
            y=alt.Y("daily_return_pct:Q", title="Daily return (%)"),
            color=alt.condition(
                "datum.daily_return_pct >= 0", alt.value(UP_COLOUR), alt.value(DOWN_COLOUR)
            ),
            tooltip=[
                alt.Tooltip("date:T", title="Date"),
                alt.Tooltip("daily_return_pct:Q", title="Return (%)", format="+.2f"),
            ],
        )
        .interactive(bind_y=False)
    )


def format_number(value: float, pattern: str) -> str:
    """Format a number, showing a dash when it is missing."""
    return "–" if pd.isna(value) else pattern.format(value)


def show_stock_view(prices: pd.DataFrame) -> None:
    """Detail view for one selected stock."""
    names = prices.drop_duplicates("ticker").set_index("ticker")["company_name"]
    ticker = st.selectbox(
        "Select a stock", names.index, format_func=lambda t: f"{names[t]} ({t})"
    )
    stock = prices[prices["ticker"] == ticker].sort_values("date")
    latest = stock.iloc[-1]

    st.caption(f"{latest['sector']} · latest data: {latest['date']:%d %b %Y}")
    close_col, volatility_col, volume_col = st.columns(3)
    change = latest["daily_return_pct"]
    close_col.metric(
        "Close",
        format_number(latest["close"], "₹{:,.2f}"),
        None if pd.isna(change) else f"{change:+.2f}%",
    )
    volatility_col.metric(
        f"{config.VOLATILITY_WINDOW}-day volatility",
        format_number(latest["volatility_30"], "{:.2f}%"),
    )
    volume_col.metric("Volume", f"{latest['volume']:,.0f}")

    st.subheader("Closing price and moving averages")
    st.altair_chart(price_chart(stock), width="stretch")

    st.subheader("Daily returns")
    st.altair_chart(returns_chart(stock), width="stretch")

    st.subheader("Latest data")
    table = stock.drop(columns=["ticker", "company_name", "sector"])
    table = table.sort_values("date", ascending=False).head(config.LATEST_ROWS_SHOWN)
    st.dataframe(
        table,
        hide_index=True,
        column_config={"date": st.column_config.DateColumn("date", format="YYYY-MM-DD")},
    )


def show_movers_table(container, title: str, movers: pd.DataFrame) -> None:
    """Render one gainers or losers table."""
    container.subheader(title)
    if movers.empty:
        container.info("None on this date.")
        return
    columns = ["company_name", "close", "daily_return_pct"]
    container.dataframe(
        movers[columns],
        hide_index=True,
        column_config={
            "company_name": "Company",
            "close": st.column_config.NumberColumn("Close (₹)", format="%.2f"),
            "daily_return_pct": st.column_config.NumberColumn("Return (%)", format="%+.2f"),
        },
    )


def show_summary_view(prices: pd.DataFrame) -> None:
    """Top gainers and losers on the latest date."""
    latest_date = prices["date"].max()
    reporting = prices.loc[prices["date"] == latest_date, "ticker"].nunique()
    st.caption(
        f"{latest_date:%d %b %Y} · {reporting} of {prices['ticker'].nunique()} "
        "stocks have data for this date"
    )
    gainers, losers = top_movers(prices, config.TOP_MOVERS_COUNT)
    left, right = st.columns(2)
    show_movers_table(left, f"Top {config.TOP_MOVERS_COUNT} gainers", gainers)
    show_movers_table(right, f"Top {config.TOP_MOVERS_COUNT} losers", losers)


def main() -> None:
    """Page layout."""
    st.set_page_config(page_title="NIFTY 50 Stock Dashboard", layout="wide")
    st.title("NIFTY 50 Stock Dashboard")

    try:
        prices = load_prices()
    except SQLAlchemyError as error:
        st.error("Could not read the database. Run `python pipeline.py` first.")
        st.exception(error)
        return
    if prices.empty:
        st.warning("The database has no data yet. Run `python pipeline.py` first.")
        return

    summary_tab, stock_tab = st.tabs(["Market summary", "Stock detail"])
    with summary_tab:
        show_summary_view(prices)
    with stock_tab:
        show_stock_view(prices)


# Streamlit runs this file as "__main__"; the guard lets tests import it safely.
if __name__ == "__main__":
    main()
