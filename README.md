# StockAnalysis: NIFTY 50 Stock ETL Pipeline

An automated pipeline that downloads daily stock prices for 10 NIFTY 50
companies, cleans them, adds technical metrics, stores them in a database and
shows them on a dashboard.

- **Source:** Yahoo Finance through `yfinance` (free, no API key)
- **Transform:** `pandas`
- **Storage:** SQLite by default, PostgreSQL through an environment variable
- **Dashboard:** Streamlit
- **Scheduling:** cron or Windows Task Scheduler

## Architecture

```mermaid
flowchart LR
    A[yfinance API] -->|extract.py| B[(Raw CSV<br/>data/raw)]
    B -->|transform.py| C[pandas<br/>clean, check, metrics]
    C -->|load.py| D[(SQLite / PostgreSQL)]
    D -->|dashboard.py| E[Streamlit dashboard]
    S[cron / Task Scheduler] -.->|runs daily| P[pipeline.py]
    P -.->|orchestrates| A
    D -.->|last stored date<br/>and recent history| P
```

## Project structure

```
StockAnalysis/
├── config.py          # tickers, database URL, paths, settings
├── extract.py         # download data, retry, save raw CSV
├── transform.py       # clean, data quality checks, metrics
├── load.py            # schema setup, upserts, read queries
├── pipeline.py        # runs the three steps, logging
├── dashboard.py       # Streamlit app
├── streamlit_app.py   # entry point for the deployed app
├── app.py             # ASGI wrapper used by Vercel
├── sql/schema.sql     # table definitions
├── tests/             # pytest tests
├── data/raw/          # raw CSV files (data/stocks.db is created here too)
├── logs/              # pipeline.log
├── .streamlit/        # dashboard settings (local access only)
├── pytest.ini
├── requirements.txt
└── .gitignore
```

## Setup

Requires Python 3.10 or newer and Git. Download the project:

```bash
git clone https://github.com/tishki8/StockAnalysis.git
cd StockAnalysis
```

Then run these from the project folder.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If activation is blocked, run
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first.

**Linux / macOS**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Running

```bash
python pipeline.py          # first run backfills 1 year, later runs add new days
streamlit run dashboard.py  # open http://localhost:8501
pytest                      # run the tests
```

To re-download and overwrite stored history:

```bash
python pipeline.py --full-refresh
```

To track different stocks, edit `STOCKS` in `config.py`. A new ticker is
backfilled automatically on the next run.

## How it works

| Step | What happens |
|------|--------------|
| Extract | Reads the last stored date per ticker, fetches only newer days, retries failed calls (waiting 2s, then 4s), saves a timestamped CSV |
| Transform | Converts names to snake_case, fixes types, removes duplicates, handles gaps, runs quality checks, computes metrics |
| Load | Upserts into `stocks` and `daily_prices` in one transaction |

### Metrics

| Column | Meaning |
|--------|---------|
| `daily_return_pct` | % change in close from the previous trading day |
| `ma_7`, `ma_30` | Average close over the last 7 / 30 **trading** days |
| `volatility_30` | Standard deviation of the last 30 daily returns (percentage points, not annualised) |

A metric is `NULL` until there is enough history: the first 29 rows of each stock
have no `ma_30`, and the first 30 have no `volatility_30`.

### Data quality rules

The run **fails** (nothing is loaded, exit code 1) if there are null closing
prices, negative prices or volume, or duplicate `(ticker, date)` rows.

Before the checks, cleaning removes duplicate `(ticker, date)` rows, rows with no
prices at all, and holiday placeholders (zero volume with open = high = low =
close). It fills a missing open/high/low with the close, and fills missing volume
with 0. A missing close is never filled.

### Design decisions

- **Idempotent:** `(ticker, date)` is the primary key and loads use
  `INSERT ... ON CONFLICT DO UPDATE`, so running twice never duplicates rows.
- **Incremental, with correct metrics:** a new day's 30-day average depends on
  earlier days, so the transform reads the last 30 stored rows, calculates, and
  loads only the new rows. A test checks this matches a full recalculation.
- **No partial days:** before 16:00 IST, today is ignored because the price is
  still changing.
- **Failure isolation:** if one ticker cannot be fetched, the others are still
  loaded, and the run exits with code 1. The next run fetches the missing days.
- **Raw data is kept:** every run's download is saved, so problems can be traced.

## Scheduling a daily run

The market closes at 15:30 IST, so 18:00 IST on weekdays is a safe time. Both
schedulers below use your computer's local time; adjust if it is not IST. The
computer must be on (or wake up later) for the job to run.

### Linux / macOS (cron)

Run `crontab -e` and add (replace the path):

```cron
0 18 * * 1-5 cd /path/to/StockAnalysis && .venv/bin/python pipeline.py >> logs/cron.log 2>&1
```

The five fields are minute, hour, day of month, month and day of week
(`1-5` = Monday to Friday). On macOS, cron may need Full Disk Access if the
project is in a protected folder.

### Windows (Task Scheduler)

Run in PowerShell **from the project folder** (there is no need to activate the
virtual environment, because the task calls its Python directly):

```powershell
$project = (Get-Location).Path
$action = New-ScheduledTaskAction -Execute "$project\.venv\Scripts\python.exe" -Argument "pipeline.py" -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 6:00PM
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "StockETL" -Action $action -Trigger $trigger -Settings $settings
```

`-StartWhenAvailable` runs a missed job as soon as the computer is available.

Useful commands: `Start-ScheduledTask StockETL` (run now),
`Get-ScheduledTaskInfo StockETL` (last result, 0 = success),
`Unregister-ScheduledTask StockETL` (remove).

Using the graphical interface instead: open **Task Scheduler → Create Basic
Task**, choose a weekly trigger on Monday–Friday at 18:00, choose **Start a
program**, set *Program* to the full path of `.venv\Scripts\python.exe`,
*Arguments* to `pipeline.py` and *Start in* to the project folder.

Check `logs/pipeline.log` to see what each run did.

## Deploying the dashboard

[Streamlit Community Cloud](https://share.streamlit.io) hosts the app for free:

1. Push this project to a GitHub repository.
2. Sign in at share.streamlit.io with GitHub and choose **Create app**.
3. Select the repository and the `main` branch, and set **Main file path** to
   `streamlit_app.py`.
4. Deploy. The first visit takes a little longer while data is backfilled.

`streamlit_app.py` runs the pipeline at most once an hour when someone visits,
then shows the dashboard. The host's disk is temporary, so after a restart the
SQLite database is rebuilt with one year of data. To keep history permanently,
add a hosted PostgreSQL `DATABASE_URL` in the app's **Secrets** settings.

### Vercel

`app.py` exposes the dashboard as an ASGI app, which Vercel's Python runtime can
serve. At [vercel.com/new](https://vercel.com/new), import the GitHub repository,
keep the default build settings and deploy. Fluid compute must be enabled (the
default for new projects) because Streamlit needs WebSockets.

Vercel is not designed around Streamlit, so expect these limits:

- A connection closes when the function reaches its maximum duration (300 seconds
  on the Hobby plan). The page then reconnects and may reset your selections.
- The first visit to a new instance is slow, because it starts up and backfills
  the data again.
- The database lives in temporary storage unless `DATABASE_URL` is set.

## Using PostgreSQL

Set `DATABASE_URL`; no code changes are needed. For a local test database with
Docker (choose your own password):

```bash
docker run --name stocks-db -e POSTGRES_PASSWORD=<password> -e POSTGRES_DB=stocks -p 5432:5432 -d postgres:17
```

```powershell
# Windows PowerShell (current window only)
$env:DATABASE_URL = "postgresql+psycopg2://postgres:<password>@localhost:5432/stocks"
```

```bash
# Linux / macOS
export DATABASE_URL="postgresql+psycopg2://postgres:<password>@localhost:5432/stocks"
```

Then run the pipeline and dashboard as usual. Scheduled jobs do not see variables
set in your terminal: on Windows save it as a user environment variable, and in
cron define it at the top of the crontab. Never commit a real password.

## Example SQL queries

These run on both SQLite and PostgreSQL. For SQLite, open `data/stocks.db` in
[DB Browser for SQLite](https://sqlitebrowser.org/) or the `sqlite3` shell.

**1. Highest-volatility stocks right now**

```sql
SELECT s.company_name, p.date, ROUND(CAST(p.volatility_30 AS NUMERIC), 2) AS volatility_30
FROM daily_prices AS p
JOIN stocks AS s ON s.ticker = p.ticker
WHERE p.date = (SELECT MAX(date) FROM daily_prices WHERE ticker = p.ticker)
ORDER BY p.volatility_30 DESC
LIMIT 5;
```

**2. Monthly average close per stock**

```sql
SELECT ticker,
       SUBSTR(CAST(date AS VARCHAR(10)), 1, 7) AS month,
       ROUND(CAST(AVG(close) AS NUMERIC), 2)   AS avg_close
FROM daily_prices
GROUP BY ticker, SUBSTR(CAST(date AS VARCHAR(10)), 1, 7)
ORDER BY ticker, month;
```

**3. Return over the whole stored period (window functions)**

```sql
WITH ranked AS (
    SELECT ticker, close,
           ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY date)      AS first_rank,
           ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY date DESC) AS last_rank
    FROM daily_prices
)
SELECT f.ticker,
       ROUND(CAST((l.close - f.close) * 100.0 / f.close AS NUMERIC), 2) AS period_return_pct
FROM ranked AS f
JOIN ranked AS l ON l.ticker = f.ticker AND l.last_rank = 1
WHERE f.first_rank = 1
ORDER BY period_return_pct DESC;
```

**4. Average daily volume by sector**

```sql
SELECT s.sector, ROUND(CAST(AVG(p.volume) AS NUMERIC), 0) AS avg_daily_volume
FROM daily_prices AS p
JOIN stocks AS s ON s.ticker = p.ticker
GROUP BY s.sector
ORDER BY avg_daily_volume DESC;
```

**5. Data freshness and completeness check**

```sql
SELECT ticker, COUNT(*) AS trading_days, MIN(date) AS first_date, MAX(date) AS last_date
FROM daily_prices
GROUP BY ticker
ORDER BY ticker;
```

## Known limitations

- **Yahoo Finance is unofficial.** It can rate-limit, change or return gaps.
  Upgrading `yfinance` often fixes sudden fetch errors.
- **Splits and bonus issues:** Yahoo restates past prices after these events, but
  an incremental load only adds new days. Run `python pipeline.py --full-refresh`
  when you see an unexplained jump. Prices are not adjusted for dividends.
- **Gaps in the middle:** the incremental load starts after the last stored date.
  A day that Yahoo skipped but later added is only picked up by a full refresh.
- **Strict quality checks:** if Yahoo returns a day with a missing close, the
  whole run fails until the data is fixed. Inspect the newest file in `data/raw/`.

## Possible future improvements

- **Apache Airflow** for scheduling, dependencies, retries and monitoring.
- **AWS:** raw files in S3, the pipeline in Lambda triggered by EventBridge, and
  data in RDS.
- **PostgreSQL and the pipeline in Docker Compose** for a one-command setup.
- Failure alerts by email or Slack.
- Automatic detection of splits that triggers a refresh for that ticker.
- CI (GitHub Actions) to run the tests on every push.
