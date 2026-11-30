# GNSS Integrity Monitor for UAVs

An **offline-first, defensive** tool that analyses GPS telemetry from unmanned aircraft and flags data that is
**inconsistent, corrupted, degraded or suspicious**. It explains *why* each finding was raised and lists the
benign explanations. It **never** declares that GPS spoofing has happened: telemetry alone cannot prove that.

> **All datasets shipped in `datasets/` are synthetic.** They are generated test data, not real GNSS recordings.
> The project never generates, transmits or modifies any GNSS radio signal.

| | |
|---|---|
| Language / platform | Python 3.10+ (developed and tested on macOS Apple Silicon, Python 3.12 and 3.14) |
| Runs offline | Yes: no cloud services, paid APIs or internet needed for analysis |
| Code size | about 3,700 lines of source and 2,900 lines of tests |
| Tests | **391 automated tests**, about 98 % line coverage |
| Intended hardware | u-blox NEO-M8N receiver, ZeroDrag Warp F7 flight controller (INAV 9.1.0), fixed-wing flying wing |

## Contents
1. [Introduction](#1-introduction)
2. [System architecture](#2-system-architecture)
3. [Project folder explanation](#3-project-folder-explanation)
4. [Python installation](#4-python-installation)
5. [Virtual environment setup](#5-virtual-environment-setup)
6. [Dependency installation](#6-dependency-installation)
7. [Dataset generation](#7-dataset-generation)
8. [Running the application](#8-running-the-application)
9. [Starting the dashboard](#9-starting-the-dashboard)
10. [Running the tests](#10-running-the-tests)
11. [Understanding anomaly reports](#11-understanding-anomaly-reports)
12. [Connecting the NEO-M8N](#12-connecting-the-neo-m8n)
13. [Known limitations](#13-known-limitations)
14. [Future development](#14-future-development)
- [Appendix A: configuration reference](#appendix-a-configuration-reference)
- [Appendix B: calibrating thresholds](#appendix-b-calibrating-thresholds-for-your-aircraft)
- [Appendix C: troubleshooting](#appendix-c-troubleshooting)
- [Appendix D: glossary](#appendix-d-glossary)

---

## 1. Introduction

### What it does
A GNSS receiver reports position, speed, time and quality indicators, and a flight controller trusts them.
This project checks whether that stream *behaves like a real aircraft's GPS*. It looks for:

1. sudden position jumps and impossible position-derived speed
2. impossible or implausible reported groundspeed, and disagreement between speed and position
3. unusual GPS-derived acceleration
4. missing, duplicate, backward-moving or stale timestamps and long data gaps
5. high or rapidly changing HDOP
6. low or suddenly dropping satellite counts (correlated with HDOP, fix status and position anomalies)
7. loss or degradation of the GPS fix
8. altitude discontinuities, with an optional GNSS-vs-barometer comparison when you supply a barometric column
9. invalid coordinates, malformed rows, missing values and missing columns

It separates **normal GPS behaviour**, **measurement noise**, **degraded GNSS conditions**, **suspicious
navigation behaviour** and **invalid or missing telemetry**, and combines everything into one status:
`NORMAL`, `WARNING`, `DEGRADED` or `CRITICAL`.

### What it is *not*
* It is **not a spoofing detector**. It detects *inconsistencies*. Multipath, receiver faults, power
  interruptions, poor antenna placement and electrical interference produce the same symptoms, and the
  reports always say so.
* It is **not certified avionics** and must not be the sole basis for any flight-safety decision.
* It does **not** replace an EKF, RAIM, or inertial/barometric cross-checks inside the flight controller.

### Design principles
* **Offline first.** Analysis needs only Python and the packages in `requirements.txt`.
* **Never invent data.** A missing value stays missing (`NaN`/empty), never zero. Invalid records are
  kept in a diagnostic file instead of being silently dropped.
* **No hidden thresholds.** Every limit lives in `config.yaml`; a test relaxes all of them at once and
  confirms only structural faults remain. **The thresholds are uncalibrated starting values**
  (see [Appendix B](#appendix-b-calibrating-thresholds-for-your-aircraft)).
* **One fault, one event.** A single physical fault usually trips several detectors. The risk engine groups
  them and does not add strongly correlated evidence twice.
* **Read-only hardware access.** The receiver logger can only read; any attempt to write to the serial
  port is blocked and tested.
* **Explain everything.** Each anomaly carries what was observed, what was expected, why it matters and
  the possible benign causes.

### Quick start (macOS)
```bash
cd gnss_integrity_monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python generate_datasets.py                       # synthetic test data
python main.py --input datasets/mixed_anomalies.csv
streamlit run dashboard/app.py                    # interactive dashboard
python verify_system.py                           # confirms the whole installation
```

---

## 2. System architecture

```
 +-------------------------------- OFFLINE ANALYSIS ENGINE (no hardware, no internet) --------------------------------+
 |                                                                                                                      |
 |  CSV file --> data_loader --> data_validator --> gps_preprocessor --> 8 detectors --> risk_engine --> report_generator |
 |  (datasets/   raw strings,    valid / invalid     typed columns,      position, speed,    events,        text summary,  |
 |   or your     bad rows kept   split, diagnostics  elapsed time        acceleration,       scoring,       CSV and JSON   |
 |   logs)                                                               timestamp, HDOP,    status                        |
 |                                                                       satellites, fix,                  |            |
 |                                                                       altitude                          v            |
 |                                                                                              Streamlit dashboard      |
 +----------------------------------------------------------------------------------------------------------------------+
                                                   ^
                                                   | the ONLY connection is a CSV file
 +--------------------------- OPTIONAL LIVE RECEIVER LOGGER (read-only) ---------------------------+
 |  NEO-M8N (NMEA text) --> gps_receiver: checksum check, epoch assembly --> CSV in data/raw/       |
 |  or a recorded .txt NMEA file (--replay)                                                         |
 +--------------------------------------------------------------------------------------------------+
```

| Module | Responsibility |
|---|---|
| `src/config_loader.py` | Loads `config.yaml` and overlays the selected aircraft profile. Unknown profile names are errors. |
| `src/data_loader.py` | Reads the CSV defensively (BOM, odd line endings, wrong field counts, huge fields). Never raises on bad content. |
| `src/data_validator.py` | Applies the validation rules; splits records into valid and invalid; produces readable messages. |
| `src/gps_preprocessor.py` | Converts to typed columns, normalises fix types, adds elapsed time; `ingest_file()` runs load, validate and preprocess. |
| `src/geo_utils.py` | Haversine distance (R = 6,371,000 m) and bearing. |
| `src/detectors/*.py` | Eight independent detectors sharing the result types in `base.py`. |
| `src/risk_engine.py` | Groups anomalies into events, scores them, classifies the nature of the findings and sets the status. |
| `src/report_generator.py` | Terminal summary, anomaly CSV, events CSV and JSON report. |
| `src/gps_receiver.py` | Optional read-only NMEA logger (serial or file replay) that writes the same CSV format. |
| `dashboard/` | Streamlit app and Plotly/Folium plot builders. |
| `main.py` | Command-line entry point. |
| `generate_datasets.py` | Seeded synthetic dataset generator. |
| `verify_system.py` | One-command installation and system check. |

**Data flow in detail**

1. **Load.** Every value stays a raw string. Rows with the wrong number of fields are recorded, not lost.
2. **Validate.** *Errors* (bad or missing timestamp, latitude or longitude) remove a record from the analysis
   set but keep it in `*_invalid_records.csv`. *Warnings* (a bad optional field) keep the record and set
   the value to missing. Out-of-range values such as a negative speed are kept so the detectors can flag
   them. Empty coordinates are accepted when the receiver itself reports `NO_FIX`.
3. **Preprocess.** Typed columns, `fix_type` normalised to `NO_FIX/2D/3D/UNKNOWN`, `dt_s` (seconds since the
   previous record). File order is preserved because duplicate or backward timestamps are anomalies.
4. **Detect.** Each detector returns anomalies plus the per-record metrics it computed.
5. **Assess.** The risk engine merges anomalies that occur within `correlation_window_s` into *events*,
   scores them and reports an overall status.
6. **Report.** Text, CSV, JSON, or the dashboard.

---

## 3. Project folder explanation

```
gnss_integrity_monitor/
├── main.py                    command-line analysis
├── generate_datasets.py       synthetic dataset generator (seeded, reproducible)
├── verify_system.py           one-command system verification
├── config.yaml                ALL thresholds, aircraft profiles, risk weights, receiver settings
├── requirements.txt           dependencies, each one explained
├── pytest.ini                 test configuration and the "slow" marker
├── README.md                  this file
│
├── data/
│   ├── raw/                   live receiver CSV logs are written here
│   ├── processed/             processed telemetry, invalid records, validation issues (per run)
│   └── reports/               anomaly CSV, events CSV and JSON report (per run)
│
├── datasets/                  8 synthetic CSV datasets + sample_nmea.txt (synthetic NMEA text)
│
├── src/
│   ├── config_loader.py  data_loader.py  data_validator.py  gps_preprocessor.py  geo_utils.py
│   ├── risk_engine.py  report_generator.py  gps_receiver.py
│   └── detectors/
│       ├── base.py                 shared Anomaly / DetectorResult types and helpers
│       ├── position_detector.py    jumps, implied speed
│       ├── speed_detector.py       impossible speed, sudden changes, speed vs position
│       ├── acceleration_detector.py
│       ├── timestamp_detector.py   duplicates, backward, gaps, stale data
│       ├── hdop_detector.py
│       ├── satellite_detector.py
│       ├── fix_detector.py
│       └── altitude_detector.py
│
├── dashboard/
│   ├── app.py                 Streamlit application (sections A-F)
│   └── visualizations.py      Plotly figures and Folium map (no Streamlit dependency, unit-tested)
│
└── tests/                     pytest suite (see section 10)
```
Generated folders (`data/*`) are empty in a fresh checkout apart from `.gitkeep` files.

---

## 4. Python installation

You need **Python 3.10 or newer**. The project was developed on a MacBook Air M4 (Apple Silicon) and
tested on Python 3.12 and 3.14.

```bash
python3 --version                      # should print 3.10 or higher
python3 -c "import platform; print(platform.machine())"     # arm64 = native Apple Silicon
```

If Python is missing or too old, install it either way:

* **python.org installer** for macOS (choose the universal/Apple Silicon build), or
* **Homebrew:** `brew install python@3.12`

> If your prompt shows `(base)` you also have Conda. That is fine: once the project's `.venv` is
> activated, Conda is not used by this project.

## 5. Virtual environment setup

Run from the project folder (the one containing `main.py`):

```bash
python3 -m venv .venv                  # create the environment (once)
source .venv/bin/activate              # activate it (every new terminal)
python --version                       # confirm the interpreter
which python                           # should point inside .../gnss_integrity_monitor/.venv/
```
Your prompt starts with `(.venv)` while it is active. Leave it with `deactivate`.

**VS Code:** press `Cmd+Shift+P`, choose *Python: Select Interpreter*, and pick the one inside `.venv`.
Open the integrated terminal with *Terminal > New Terminal*; it activates `.venv` automatically.

If the environment ever breaks, delete and recreate it: `rm -rf .venv`, then repeat the steps above.

## 6. Dependency installation

```bash
pip install --upgrade pip
pip install -r requirements.txt
python verify_system.py --quick        # confirms every dependency imports
```

| Package | Why it is needed |
|---|---|
| `numpy` | Array maths in the detectors and the Haversine function. |
| `pandas` | CSV handling and time-series operations. |
| `PyYAML` | Reads `config.yaml`. |
| `streamlit` | The interactive dashboard. |
| `plotly` | Interactive charts and the offline trajectory plot (its JavaScript ships with the package). |
| `folium` | Optional Folium map (base-map tiles are off by default, so no internet is needed). |
| `streamlit-folium` | Displays Folium maps inside Streamlit. |
| `pyserial` | Read-only serial access for the NEO-M8N logger. Imported lazily; offline analysis never needs it. |
| `pytest` | The test suite. |
| `pytest-cov` | Optional coverage report. |

All packages publish native Apple Silicon wheels, so nothing needs compiling.

---

## 7. Dataset generation

```bash
python generate_datasets.py
```
This (re)creates the eight CSV files in `datasets/`. Fixed random seeds make the output **identical on every
run**, and a test fails if the committed files ever differ from the generator. The files are marked
synthetic: the analyser labels anything in a folder named `datasets/` as *SYNTHETIC* and the dashboard
and JSON reports carry that label.

| File | Seed | Contents |
|---|---|---|
| `normal_gps.csv` | 1 | 300 s of smooth 1 Hz flight: gentle turns, about 1 m noise, 10-14 satellites, HDOP near 0.9 |
| `position_jump.csv` | 2 | one sudden, persistent 720 m position offset at record 150 |
| `speed_anomaly.csv` | 3 | five samples of 95 m/s groundspeed (records 120-124) and one negative speed (record 160) |
| `timestamp_anomaly.csv` | 4 | a duplicate timestamp, 5 missing records (a 6 s gap) and a backward timestamp |
| `hdop_anomaly.csv` | 5 | HDOP rising from 0.9 to about 6 over 100 s with fewer satellites, plus a sudden 9.5 spike |
| `gps_dropout.csv` | 6 | 30 consecutive records removed |
| `invalid_coordinates.csv` | 7 | latitude 95.2, longitude -200.5, an empty latitude and a non-numeric longitude |
| `mixed_anomalies.csv` | 8 | all of the above combined |
| `sample_nmea.txt` | - | 60 s of synthetic NMEA 0183 text for trying the receiver logger without hardware |

### CSV format
```
timestamp,latitude,longitude,altitude,groundspeed,course,satellites,hdop,vdop,fix_type
2026-11-20T10:00:00,28.613900,77.209000,215,12.5,90,12,0.9,1.2,3D
```
Units: degrees, metres, **metres per second**, degrees (course), ISO-8601 timestamps (naive times are
treated as UTC). `fix_type` accepts `3D`, `2D`, `NO_FIX` (also `No Fix`) and anything else becomes `UNKNOWN`.
An optional `baro_altitude` column enables the GNSS-vs-barometer comparison.

---

## 8. Running the application

```bash
python main.py --input datasets/normal_gps.csv
python main.py --input datasets/position_jump.csv
python main.py --input datasets/mixed_anomalies.csv
python main.py --input datasets/mixed_anomalies.csv --verbose        # every anomaly, per detector
python main.py --input my_flight.csv --profile quad_reference        # another aircraft profile
python main.py --input my_flight.csv --config my_config.yaml --no-save
```

| Option | Meaning |
|---|---|
| `--input FILE` | GPS CSV to analyse (required). |
| `--profile NAME` | Aircraft profile from `config.yaml` (default: `aircraft.active_profile`). Unknown names are an error. |
| `--config FILE` | Alternative configuration file. |
| `--no-save` | Print only; write no files. |
| `--verbose` | List individual anomalies per detector (all are always saved to the report). |

**Exit codes:** `0` success, `1` no records could be read, `2` configuration or usage error.

### What you get
The terminal shows an ingestion summary, then the integrity assessment: overall status and score, the
nature of the findings, a status for each detector, and the highest-scoring events with their explanations
and benign causes. Each run also saves (unless `--no-save`):

| File | Contents |
|---|---|
| `data/processed/<name>_processed.csv` | Typed telemetry used for analysis |
| `data/processed/<name>_invalid_records.csv` | Records excluded from analysis, with the reason |
| `data/processed/<name>_validation_issues.csv` | Every validation message with its CSV line number |
| `data/reports/<name>_anomalies.csv` | Every anomaly with its event, family and score |
| `data/reports/<name>_events.csv` | Correlated anomaly groups |
| `data/reports/<name>_report.json` | Everything above in machine-readable form |

### Expected results for the bundled datasets
| Dataset | Records | Invalid | Status | Score | Anomalies | Events |
|---|---:|---:|---|---:|---:|---:|
| `normal_gps.csv` | 300 | 0 | NORMAL | 0 | 0 | 0 |
| `position_jump.csv` | 300 | 0 | DEGRADED | 6 | 2 | 1 |
| `speed_anomaly.csv` | 300 | 0 | DEGRADED | 9 | 14 | 2 |
| `timestamp_anomaly.csv` | 295 | 0 | DEGRADED | 7.2 | 3 | 3 |
| `hdop_anomaly.csv` | 300 | 0 | DEGRADED | 9.6 | 6 | 4 |
| `gps_dropout.csv` | 270 | 0 | WARNING | 1.8 | 1 | 1 |
| `invalid_coordinates.csv` | 300 | 4 | WARNING | 2.4 | 2 | 2 |
| `mixed_anomalies.csv` | 295 | 4 | CRITICAL | 30.3 | 26 | 9 |

`python verify_system.py` re-checks exactly these numbers.

---

## 9. Starting the dashboard

```bash
source .venv/bin/activate
streamlit run dashboard/app.py
```
Streamlit opens `http://localhost:8501`. Stop it with `Ctrl+C`. Run it **from the project root**.

* The first launch may ask for an e-mail address; press Enter to skip. To opt out of usage statistics, add
  `[browser]` and `gatherUsageStats = false` to `~/.streamlit/config.toml`.
* The dashboard analyses files locally and works offline.

**Sidebar:** choose the aircraft profile, pick a bundled dataset or upload your own CSV, and choose the chart
x-axis (timestamp or record index).

| Tab | Shows |
|---|---|
| **A. Overview** | Dataset name, total / valid / invalid records, overall status in a colour-coded box, total anomalies, per-detector status, how the score is computed, alternative explanations, invalid records kept for diagnosis. A banner says whether the data is synthetic or user-supplied with unverified origin. |
| **B. Map** | Trajectory with start, end and anomaly markers (colour = severity). *Offline plot (Plotly)* always works; *Folium map* is an alternative whose online base-map tiles are optional. The synthetic label is drawn on the map. |
| **C. Telemetry** | Interactive charts for latitude, longitude, altitude, groundspeed, course, satellites, HDOP and VDOP, with the relevant anomalies marked, plus a reported-vs-position-derived speed check. |
| **D. Anomaly report** | Filterable table (severity, detector, event): timestamp, type, severity, observed value, expected behaviour, explanation, possible benign causes; plus the event list. |
| **E. Dataset comparison** | Compare bundled datasets and uploaded CSVs: summary table, risk-score bar chart, overlay of any telemetry series. |
| **F. Export** | Download the anomaly report (CSV and JSON), processed telemetry CSV and invalid-records CSV. |

---

## 10. Running the tests

```bash
python -m pytest -q                               # everything (391 tests, under a minute)
python -m pytest -q -m "not slow"                 # skip performance/fuzz tests (about 10-20 seconds)
python -m pytest -q --cov=src --cov=dashboard --cov=main --cov=generate_datasets
python verify_system.py --with-tests              # full verification including the test suite
```

| Test file | What it protects |
|---|---|
| `test_cli.py` (11 tests) | Command line, exit codes, saved files, profiles |
| `test_config.py` (15 tests) | Config loading, profiles, no hardcoded thresholds |
| `test_dashboard.py` (14 tests) | Plot/map builders and headless runs of the Streamlit app |
| `test_data_validator.py` (15 tests) | Loading, every validation rule, missing values, malformed rows, empty files |
| `test_detection_matrix.py` (27 tests) | Golden matrix: exactly which anomalies each dataset must produce |
| `test_end_to_end.py` (14 tests) | Realistic faults written as CSV and analysed end to end |
| `test_generate_datasets.py` (13 tests) | Generator reproducibility and injected anomalies |
| `test_gps_receiver.py` (107 tests) | NMEA parsing, epochs, disconnects, read-only guarantee, replay |
| `test_position_detector.py` (24 tests) | Haversine, position jumps, gaps, zero/negative elapsed time |
| `test_quality_detectors.py` (34 tests) | HDOP, satellite, fix and altitude monitoring (incl. barometric comparison) |
| `test_risk_engine.py` (34 tests) | Event grouping, scoring, statuses, no double counting, reports |
| `test_robustness.py` (45 tests) | Hostile inputs, fuzzing, performance, false-alarm sweep |
| `test_speed_detector.py` (18 tests) | Speed and acceleration detectors |
| `test_timestamp_detector.py` (15 tests) | Duplicates, backward timestamps, gaps, stale data |
| `test_verify_system.py` (5 tests) | The verification script itself |

The suite checks both normal and anomalous datasets, every validation rule, each detector's thresholds
and edge cases (empty input, a single record, NaN, duplicate and backward timestamps, large gaps), the
exact anomalies each synthetic dataset must produce (a *golden matrix*), that no threshold is hardcoded,
hostile and randomly corrupted CSV files, worst-case performance, the command line, the dashboard (headless),
and the receiver logger including its read-only guarantee.

`verify_system.py` is a separate, quick health check: dependencies, project structure, configuration,
reproducible datasets, expected assessments, report generation, bad-input handling, receiver replay,
source hygiene, the offline guarantee, and (unless `--quick`) the dashboard.

---

## 11. Understanding anomaly reports

### The four statuses
| Status | Meaning | Suggested response |
|---|---|---|
| `NORMAL` | No anomaly exceeded a threshold. | Nothing flagged. This does **not** prove the signals are authentic. |
| `WARNING` | Minor findings, often data-availability issues. | Review the events; check logging and receiver output. |
| `DEGRADED` | Meaningful findings: a real fault or poor conditions. | Investigate before relying on this data; compare with other sensors. |
| `CRITICAL` | Serious or multiple independent findings, or no usable data. | Treat the GNSS data as unreliable until explained. |

### How the score is built
1. Every anomaly has a **severity** (`low` 1, `medium` 3, `high` 6) multiplied by its **family weight**:
   kinematic (position, speed, acceleration) 1.0, vertical 0.8, timing 0.6, signal quality (HDOP, satellites,
   fix) 0.6, data validity 0.6.
2. Anomalies within 5 seconds of each other become one **event**.
3. An event scores its strongest family in full plus **half** of each additional family. Detectors in the
   same family are strongly correlated and are *not* summed.
4. The total of all events is compared with the thresholds: warning at 1.5, degraded at 5, critical at 12.
   No valid records at all is always `CRITICAL`.
5. Anomalies with weight 0 (currently `constant_satellite_count`) are informational: listed in reports, but
   they do not change the status.

All of these numbers are in `config.yaml` under `risk` and are **uncalibrated starting values**. For example,
a single large position jump scores `DEGRADED` (6 points). If you consider that `CRITICAL`, raise the weights
or lower `status_thresholds.critical`.

### The nature of the findings
| Category | Comes from | Typical meaning |
|---|---|---|
| Suspicious navigation behaviour | position, speed, acceleration, altitude | The *motion* in the data is inconsistent. |
| Degraded GNSS conditions | HDOP, satellites, fix | The *signal environment* looks poor. |
| Invalid or missing telemetry | timestamps, validation | The *data stream* has gaps or corruption. |
| Normal GPS behaviour | none | Within configured noise allowances. |

Each event also carries a **context note**. For example, a position jump with no accompanying HDOP,
satellite or fix degradation says that this neither rules out receiver faults, multipath or interference nor
indicates spoofing, and that the cause cannot be determined from this telemetry alone.

### Reading one anomaly
```
[HIGH] position_jump  line 152  2026-11-20 10:02:30
  observed : 726.9 m in 1.00 s (implied 726.9 m/s)
  expected : displacement <= 17.9 m for the elapsed time and reported speed
  why      : Position moved 726.9 m from the previous record, more than the 17.9 m allowed ...
  benign?  : multipath reflections, receiver re-acquisition after signal loss, lost or dropped records,
             timestamp errors, antenna placement problems, power interruptions or electrical interference
```
`source_line` is the line in your CSV (header = line 1); `record_index` is the 0-based position among the
valid records.

### Anomaly types
| Detector | Type | Severity | Meaning |
|---|---|---|---|
| position | `position_jump` | high | Step larger than the jump threshold *and* larger than reported speed allows (gaps are accounted for). |
| position | `implied_speed_exceeded` | medium | Noise-adjusted position-derived speed above the limit, below the jump threshold. |
| speed | `negative_groundspeed` | medium | Impossible value. |
| speed | `excessive_groundspeed` | high | Above the aircraft-specific maximum. |
| speed | `sudden_speed_increase` / `_decrease` | medium | Large change between consecutive samples (skipped across gaps). |
| speed | `speed_position_disagreement` | medium | Reported speed differs from position-derived speed beyond tolerance plus noise. |
| acceleration | `excessive_acceleration` / `_deceleration` | medium, high above 2x limit | GPS-derived speed-change rate (not an accelerometer reading). |
| timestamp | `duplicate_timestamp` | medium | Same time as the previous in-order record. |
| timestamp | `backward_timestamp` | high | Time moved backwards. |
| timestamp | `long_data_gap` | medium | Gap above `max_data_gap_s`, with an estimate of missing records. |
| timestamp | `unexpected_interval` / `short_interval` | low | Interval outside the tolerance of the expected rate. |
| timestamp | `stale_gps_data` | medium | Identical position/altitude/speed/course repeated for `stale_after_s`. |
| timestamp | `missing_timestamp` | medium | No usable timestamp. |
| hdop | `high_hdop` | medium, high at the critical level | Episode of poor geometry (one finding per episode). |
| hdop | `sudden_hdop_increase` | medium | Jump between consecutive samples. |
| hdop | `rapid_hdop_fluctuation` | low | Large rolling standard deviation. |
| hdop | `missing_hdop` | low | No usable HDOP. |
| satellites | `low_satellite_count` | low / medium | Below the warning / minimum count. |
| satellites | `sudden_satellite_drop` | low, medium if correlated | Correlated with an HDOP rise, fix loss or position anomaly within 5 s. Not proof of jamming. |
| satellites | `missing_satellite_count` | low | No satellite count. |
| satellites | `constant_satellite_count` | low, informational | Identical count for 300 s or more. |
| fix | `loss_of_fix` | high | `NO_FIX` period. Any position values in it must not be trusted. |
| fix | `degraded_fix_2d` | medium | Only a 2D fix; altitude unreliable. |
| fix | `missing_fix_information` | low | Fix status unknown. |
| fix | `fix_instability` | medium | Repeated fix changes in a short time. A 3D fix alone never guarantees integrity. |
| altitude | `altitude_discontinuity` | medium | Step above the jump limit and above what vertical speed allows. |
| altitude | `implausible_vertical_speed` | low | Vertical speed above the limit. |
| altitude | `missing_altitude` | low | No altitude. |
| altitude | `gnss_baro_altitude_change_mismatch` | medium | Optional. Compares *changes* only, never absolute levels. |
| validation | `invalid_records` | low / medium / high | Share of records excluded from analysis. |
| validation | `missing_columns` | medium | Required columns absent. |
| validation | `no_usable_telemetry` | high | No valid records. Forces `CRITICAL`. |

### Investigation checklist
* **Suspicious navigation behaviour:** compare with barometric altitude, airspeed, IMU or the flight
  controller's EKF; check the antenna mounting and nearby transmitters; check whether it repeats on the ground.
* **Degraded GNSS conditions:** check sky view, antenna orientation during banking, cable and power quality.
* **Invalid or missing telemetry:** check logging, serial wiring, the receiver output rate and file corruption.
* In every case, repeat the flight or ground test before drawing conclusions.

### Machine-readable files
`<name>_report.json` contains `overall_status`, `total_score`, `thresholds`, `categories`, `interpretation`,
`alternative_causes`, `disclaimer`, `detector_statuses`, `events`, the full `anomalies` list, `data_origin`
and `aircraft_profile`. `<name>_anomalies.csv` has one row per anomaly with `detector`, `anomaly_type`,
`severity`, `timestamp`, `record_index`, `source_line`, `latitude`, `longitude`, `observed`, `expected`,
`explanation`, `possible_benign_causes`, `family`, `weighted_score` and `event_id`.

---

## 12. Connecting the NEO-M8N

The receiver logger is **read-only and separate** from the analysis engine. It reads NMEA text and writes a
CSV; you analyse the CSV afterwards. It never sends commands, never changes the receiver's configuration,
and does not generate or transmit any signal.

### Hardware
* A computer cannot read the receiver *through* the flight controller. Connect the GPS module directly to the
  Mac, either by **USB** (if your module has it) or by a **USB-to-serial adapter**.
* Most GPS modules use **3.3 V logic**. Use a 3.3 V adapter and check your module's datasheet; connecting
  5 V signals to 3.3 V pins can damage the module. Wire adapter RX to module TX, adapter TX to module RX
  (TX is not used by this software), and ground to ground.
* Do ground tests only, with the antenna outdoors or at a window with a clear sky view. The first fix can
  take minutes.
* Some adapter chips need a driver on macOS; if no port appears, install the manufacturer's driver.

### Finding the port
```bash
python -m src.gps_receiver --list-ports
```
On macOS the receiver appears as `/dev/cu.usbmodem...` (USB) or `/dev/cu.usbserial...` (adapter).
Use the `cu.` form, not `tty.`.

### Recording
```bash
python -m src.gps_receiver --port /dev/cu.usbmodem14101 --baud 9600 --duration 300
python main.py --input data/raw/receiver_<timestamp>.csv
```
The NEO-M8N's UART default is **9600 baud** and its default NMEA output includes GGA, GSA, GSV and RMC
(plus GLL and VTG, which are ignored). A USB connection ignores the baud rate. Set `receiver.port`
and `receiver.baud_rate` in `config.yaml` to avoid typing them.

| Option | Meaning |
|---|---|
| `--port`, `--baud` | Serial port and baud rate. |
| `--output FILE` | CSV to write (default `data/raw/receiver_<UTC time>.csv`). Existing files are never overwritten unless you add `--overwrite` or `--append`. |
| `--duration S`, `--max-records N` | Stop automatically. |
| `--no-reconnect` | Do not reopen the port after a disconnect. |
| `--replay FILE` | Read a recorded NMEA text file instead of a port (try `datasets/sample_nmea.txt`). |
| `--list-ports` | Show serial ports and exit. |

### What it extracts
Latitude, longitude, altitude (GGA), UTC timestamp, groundspeed and course (RMC), fix type and VDOP (GSA),
satellites used and HDOP (GGA), and satellites in view (GSV, counted but not written to the CSV).

### Behaviour you can rely on
* **Checksums** are verified; corrupt sentences are counted and ignored.
* **Not every receiver sends every sentence.** Missing values stay *empty* (never zero). The end-of-run summary
  states which sentence types were never seen and what that costs you (for example, without GSA the fix
  dimension is `UNKNOWN`).
* **Date and time.** The date comes from RMC. Without RMC, or when a receiver sends no time before its
  first fix, the host clock is used and the count is reported.
* **Disconnections.** The port is closed, the logger waits `reconnect_delay_s` and reopens it, up to
  `max_reconnect_attempts` (0 = forever). Every record is flushed to disk immediately, so little is lost.
* **Ctrl+C** stops cleanly and saves what was read.
* **No-fix periods** appear as `NO_FIX` records with empty coordinates, which the analysis engine keeps so loss
  of fix stays visible.

> The serial layer is verified with recorded NMEA text and simulated serial ports. It has not been tested
> against a physical NEO-M8N by the author of this documentation; run a short ground test and compare the
> output with the receiver's own view (for example u-blox u-center) before trusting it.

---

## 13. Known limitations

**Detection science**
* **Thresholds are uncalibrated.** They are reasonable starting points for a small fixed-wing, not validated
  values. Too tight causes false alarms; too loose misses events. Calibrate with your own known-good flights.
* **Anomalies are not attributions.** Spoofing, jamming, multipath, receiver faults and logging faults can
  look alike. The tool does not use signal-level evidence (C/N0, raw measurements, signal authentication).
* **Detectors use fixed limits.** They do not adapt to flight phase (launch, landing, aggressive turns) or to
  wind, so reported-vs-position speed can disagree legitimately in sharp turns.
* **A consistent, slowly drifting spoof would not trip jump detectors.** Position, speed and timing could stay
  physically plausible. Independent sensors (IMU, barometer, airspeed) are needed for that case; only an
  optional barometric altitude comparison is implemented.
* **Reported speed is trusted as a reference (capped at the aircraft maximum).** A deliberately falsified,
  self-consistent stream is outside what a single receiver's output can reveal.
* **GPS-derived acceleration is not an accelerometer measurement.** It ignores direction change and lags.
* **HDOP is geometry only.** A low HDOP never shows that signals are authentic.
* **Spherical Earth.** Haversine with R = 6,371,000 m differs from WGS-84 by up to about 0.3 %, negligible
  next to GNSS noise at these distances.

**Data handling**
* Timestamps must be ISO-8601; epoch-second timestamps are treated as unparseable. Two-digit NMEA years are
  read as 20yy.
* The expected sampling rate is a single configured value (default 1 Hz); variable-rate logs need tuning.
* Correlation uses one fixed time window (5 s). Events spanning a longer time are split.
* Multi-constellation receivers: the lowest fix mode reported by any GSA sentence in an epoch is used.
* A record without a valid timestamp is excluded from analysis (kept in diagnostics).

**Software and hardware**
* Analysis is offline. The receiver logger records to CSV; the dashboard does not stream live data.
* Only NMEA 0183 is read. UBX binary messages, INAV blackbox files and MSP/MAVLink telemetry are not supported.
* The serial layer is unverified against a physical receiver (see section 12).
* The dashboard is a single-user local tool with no authentication.
* Tested on macOS (Apple Silicon) and Linux; Windows is untested.

---

## 14. Future development

* **Calibration tool:** derive thresholds from a set of known-good logs (percentile-based) and write a
  proposed `config.yaml`.
* **Real-flight validation:** collect labelled flights from the Warp F7 / NEO-M8N setup and measure false
  alarm and detection rates.
* **INAV blackbox and MSP import:** analyse the flight controller's own logs (after `blackbox_decode`) and
  read-only MSP telemetry.
* **Sensor cross-checks:** IMU, barometer and airspeed consistency; innovation (residual) tests against a
  simple navigation filter.
* **Signal-level monitoring:** per-satellite C/N0 and UBX-NAV-SIG/NAV-STATUS for jamming and interference
  indicators.
* **Adaptive thresholds:** flight-phase-aware limits (takeoff, cruise, turn, landing).
* **Live analysis:** streaming detectors and a live dashboard mode on top of the receiver logger.
* **Multiple receivers:** compare two receivers or antennas for common-mode anomalies.
* **Reporting:** HTML/PDF flight reports; export to Google Earth (KML).
* **Engineering:** continuous integration, a pip-installable package, Windows support and a Docker image.

---

## Appendix A: configuration reference

Everything below is in `config.yaml`. Aircraft profiles (`aircraft.profiles`) override the global values;
select one with `aircraft.active_profile` or `--profile`. **All numbers are uncalibrated starting values.**

| Section.key | Default | Meaning |
|---|---|---|
| `sampling.expected_rate_hz` | 1.0 | Nominal update rate; interval = 1 / rate |
| `sampling.interval_tolerance_fraction` | 0.5 | Accepted jitter around the expected interval |
| `sampling.max_data_gap_s` | 5.0 | Longer gaps are `long_data_gap`; steps across gaps are not judged |
| `sampling.stale_after_s` | 3.0 | Identical content this long is stale |
| `position.noise_allowance_m` | 5.0 | Horizontal noise tolerated before a displacement counts |
| `position.jump_threshold_m` | 150 | A step must exceed this and what reported speed allows |
| `position.max_implied_speed_mps` | 60 | Noise-adjusted position-derived speed limit |
| `position.min_elapsed_for_speed_s` | 0.2 | Shorter intervals are not used for speed |
| `position.reported_speed_margin_fraction` | 0.3 | Allowed displacement = noise + dt x speed x (1 + margin) |
| `speed.max_groundspeed_mps` | 45 (profile: 40) | Aircraft maximum groundspeed |
| `speed.max_speed_step_mps` | 8 | Largest plausible change between samples |
| `speed.reported_vs_implied_tolerance_mps` | 8 | Allowed disagreement (plus a position-noise term) |
| `acceleration.max_accel_mps2` / `max_decel_mps2` | 8 / 10 (profile: 6 / 8) | GPS-derived limits |
| `acceleration.speed_uncertainty_mps` | 0.5 | Speed change below this is noise |
| `hdop.warning` / `critical` | 2 / 5 | Geometry thresholds |
| `hdop.max_step` | 1.5 | Sudden increase between samples |
| `hdop.fluctuation_window` / `fluctuation_std` | 10 / 1.0 | Rolling-window fluctuation test |
| `satellites.minimum_count` / `warning_count` | 6 / 8 | Low-count levels |
| `satellites.max_sudden_drop` | 4 | Drop between consecutive samples |
| `fix.flap_transitions` / `flap_window_s` | 3 / 10 | Fix-instability test |
| `altitude.max_jump_m` | 30 | Altitude discontinuity step |
| `altitude.max_vertical_speed_mps` | 20 (profile: 12) | Vertical speed limit |
| `altitude.noise_allowance_m` | 3 | GNSS vertical noise allowance |
| `altitude.baro_comparison_enabled` | false | Enable GNSS-vs-baro change comparison (needs a `baro_altitude` column) |
| `risk.severity_weights` | low 1, medium 3, high 6 | Base anomaly scores |
| `risk.anomaly_type_weights` | `constant_satellite_count: 0` | Per-type override (0 = informational) |
| `risk.family_weights` | see section 11 | Detector-family multipliers |
| `risk.corroboration_factor` | 0.5 | Credit for additional families in one event |
| `risk.correlation_window_s` | 5 | Anomalies this close form one event |
| `risk.status_thresholds` | 1.5 / 5 / 12 | Warning / degraded / critical score levels |
| `receiver.*` | see file | Port, baud rate, timeouts, reconnection, checksum policy |

## Appendix B: calibrating thresholds for your aircraft

1. Record several **known-good** flights and ground runs with your real receiver and mounting.
2. Analyse each with `python main.py --input <flight>.csv --verbose`. Every finding on a known-good flight is a
   false alarm: note which threshold caused it.
3. Open the dashboard's *Telemetry* tab and look at the real ranges: groundspeed, satellites, HDOP, altitude
   steps, and the reported-vs-position speed difference.
4. Set each limit just beyond the largest normal value you observed (a common rule is 1.5 to 2 times the
   99.9th percentile), keeping the aircraft's true physical limits in mind.
5. Set `sampling.expected_rate_hz` to your receiver's actual rate.
6. Re-run all known-good flights (they should be `NORMAL`) and any flights with *known* faults (they should
   not be). Keep these logs as your regression set.
7. Store the result as a new profile under `aircraft.profiles` instead of editing the defaults.

## Appendix C: troubleshooting

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError` | The virtual environment is not active or `pip install -r requirements.txt` did not finish. |
| `ModuleNotFoundError: src` | Run commands from the project root (the folder containing `main.py`). |
| `command not found: python` | Use `python3` outside the virtual environment, `python` inside it. |
| Dashboard will not start | Run it from the project root: `streamlit run dashboard/app.py`. Check `pip list` shows `streamlit`. |
| Folium map is grey | Normal offline. Tick *Show online base-map tiles* only when connected. |
| `Unknown aircraft profile` | Use a name listed under `aircraft.profiles` in `config.yaml`. |
| A dataset test says the file is out of date | Run `python generate_datasets.py`. |
| Receiver: no ports listed | Check cable and adapter driver; try another USB port. |
| Receiver: "No valid NMEA sentences" | Wrong baud rate (try 9600 or 38400), wrong port, or TX/RX swapped. |
| Receiver: many checksum failures | Wrong baud rate or a noisy connection. |
| Receiver: permission denied | Another program (for example u-center) has the port open. |
| Everything seems wrong | `python verify_system.py` shows which part is broken. |

## Appendix D: glossary

* **GNSS** - global navigation satellite systems (GPS, GLONASS, Galileo, BeiDou).
* **HDOP / VDOP** - horizontal / vertical dilution of precision: a measure of satellite *geometry*, not of
  actual position error.
* **Fix** - the receiver's position solution: none, 2D (no altitude) or 3D.
* **Multipath** - signals reflected off surfaces, which distort position estimates.
* **Spoofing** - transmitting counterfeit GNSS signals. **Jamming** - overpowering GNSS signals with noise.
  This tool can observe symptoms consistent with either but cannot confirm them.
* **NMEA 0183** - the text protocol GPS receivers use (`GGA`, `RMC`, `GSA`, `GSV` sentences).
* **Epoch** - one set of receiver outputs for a single UTC time.
* **Implied speed** - distance between two positions divided by elapsed time.
* **Event** - a group of anomalies close in time that likely share one cause.

---

*Defensive engineering project. Use the results to ask better questions about your GNSS data, not to
declare answers.*
