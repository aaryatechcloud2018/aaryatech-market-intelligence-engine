# Aaryatech Public Data Extraction Engine (V1)

Collects public data for the Trend-versus-Sales checks and stores it as dated, validated, re-runnable files.
It is **separate from the behavioural engine** (`src/`) and shares no code with it. It runs entirely on your own
computer. It needs no account, API key or password.

| Source | How it is collected | Status |
|---|---|---|
| Statistics Canada, Retail Commodity Survey (table 20-10-0080-01) | Automatic, official Web Data Service API | Logic tested offline on synthetic fixtures. **Not yet run live by this engine.** The API route itself was checked by hand on 2026-12-04. |
| Google Trends | **You** export CSV files by hand into a folder; the engine reads them | Parser tested only on files built to Google's documented layout. **Not yet tested on a real export.** No scraping is done. |
| Aritzia quarterly results | Automatic download of the press-release page (or a saved copy) | Parser tested on synthetic tables shaped like the real release. **Not yet run live.** |

"Tested offline" means the code was checked against invented data shaped like the real responses. No real extraction
result is claimed anywhere in this repository. Your first live run is what proves each connector.

## First-time setup (Windows 10/11)

1. Install **Python 3.11** from python.org (tick "Add python.exe to PATH"). Install **Git** and **VS Code** if you do not have them.
2. Open **VS Code**, choose *File > Open Folder* and open the repository folder `aaryatech-market-intelligence-engine`.
3. Open a terminal: *Terminal > New Terminal* (PowerShell). Run these once:

```powershell
git checkout feature/public-data-extraction-engine
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m public_data_engine init
```

If PowerShell refuses to run `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and retry.
`init` creates `public_data_engine\config\settings.yaml` (your own copy; never committed) and the data folders.

4. Open `public_data_engine\config\settings.yaml` and put your email in `http.user_agent`.
5. Check it: `python -m public_data_engine check`

## Everyday use

One command (terminal with the virtual environment active):

```powershell
python -m public_data_engine run
```

or double-click `run_extraction.bat` in the repository folder. Then open `public_data\reports\data_quality_latest.md`.

| Command | What it does |
|---|---|
| `python -m public_data_engine run` | Runs every enabled source |
| `... run --only statcan` | One source (`statcan`, `google_trends`, `aritzia`; comma-separate several) |
| `... run --start 2024-01 --end 2025-12` | Another period, without editing any file |
| `... run --excel` | Also writes an Excel copy of the unified data |
| `... trends-plan` | Lists the Google Trends links to export by hand |
| `... status` | Recent runs and record counts |
| `... check` | Validates `settings.yaml` |

Result: the console shows a verdict per source: `ok`, `ok_with_warnings`, `validation_failed` (data was
read but a blocking check failed, so nothing from that source was written) or `failed` (the source could not
be reached). A failing source never stops the others.

## Where you enter things (all in `settings.yaml`)

| What | Setting |
|---|---|
| First and last month | `period.start`, `period.end` (`null` = latest) |
| Statistics Canada categories | `sources.statcan.series` (code list in the file; footwear lines are provided, commented out) |
| Google Trends terms, regions, batch size | `sources.google_trends.terms`, `geographies`, `batch_size` |
| Aritzia quarters | `sources.aritzia.releases` (add one entry per quarter: fiscal label and URL) |
| Switch a source off | `enabled: false` |

## Google Trends: the manual step

1. `python -m public_data_engine trends-plan` prints one link per (region, batch of up to 5 terms).
2. Open each link, click the download icon, choose CSV.
3. Move the files into `public_data\inbox\google_trends\`. Any file name works.
4. Run the engine. Values are a **relative interest index (0 to 100), a sample, not sales**; each batch is scaled
   separately and is not comparable across batches unless you use an anchor term. Toronto was not selectable as a
   time-series region on 2026-12-04, so it is disabled; Ontario is used.

## Aritzia: if the website blocks the download

Save the release page as HTML into `public_data\inbox\aritzia\` (name it e.g. `Q2_2027.html`); the engine uses it
automatically. Amounts are in thousands of CAD on Aritzia's fiscal calendar (not calendar quarters). Prior-year
figures from each release are stored too; if a later release restates them, the change is logged as a revision.

## What is stored where (`public_data\` in the repository folder, ignored by git)

```
public_data\
  inbox\google_trends\   your exported CSVs (input)
  inbox\aritzia\         optional saved release pages (input)
  raw\<source>\<date>\   original responses/files, untouched, never overwritten
  clean\                 one tidy CSV per source (current values)
  unified\               observations_current.csv, observations_history.csv (all versions), VERSION.json
  registry\              source_registry.csv, raw_files.csv (URL, timestamp, SHA-256 of every original)
  reports\               data_quality_<run>.md (+ data_quality_latest.md), execution_log.csv, revisions_<run>.csv
  database\public_data.db   SQLite: runs, checks, versioned observations, revisions, events
  logs\engine.log
```

Set the environment variable `PDE_DATA_ROOT` to keep this folder elsewhere (for example a OneDrive folder).

## Re-running

* Same data again: nothing is duplicated (`unchanged` counts rise, files identical to an earlier download are not re-stored).
* A new month or quarter: only the new rows are added.
* A revised number: the old version is kept (`is_current = 0`), the new one becomes current, and the change is
  listed in the quality report and `revisions_<run>.csv`. Statistics Canada revised data back to January 2024 on
  2026-07-08, so 2023 months come from an older release; this raises a `mixed_release_vintage` warning.
* A failed source: fix the cause (the report says what) and run again; retries (4, with waiting) already happen for
  network errors, 429 and 5xx responses. A 403 is not retried and means the site refused the request.

## Rules this engine enforces

Statistics Canada rows are `S3` and Aritzia rows `S2` evidence; Google Trends rows are `proxy` with
`is_sales_evidence = 0`. Never present search interest as sales, and never claim a trend caused sales.
Statistics Canada data: *Adapted from Statistics Canada, Retail Commodity Survey, table 20-10-0080-01, reference
period; this does not constitute an endorsement by Statistics Canada.* Google Trends: *Data source: Google Trends.*
Have commercial use of Google Trends and company releases checked before client delivery.

## Tests

```powershell
pip install pytest
python -m pytest tests\public_data_engine -q
```

The tests use `tests\public_data_engine\fakes.py`, which contains **synthetic, invented numbers** for offline testing only.

## Limitations (V1)

* Statistics Canada: national level only (the table has no provinces or cities).
* Google Trends: manual export; no Toronto time series; sampled, relative values.
* Aritzia: net revenue is split by country (Canada, US) and by channel (retail, digital) separately; the releases do not give a country-by-channel cross split (e.g. Canada digital).
* Not built: dashboards, SaaS, behavioural analysis, report writing.
