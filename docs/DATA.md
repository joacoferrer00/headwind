# Data

Source facts that the code depends on and that no single file states by itself. Licences and citations are in [DATA_LICENSES.md](../DATA_LICENSES.md). Column names and types of every source are in `src/headwind/schemas.py`, which the readers, the synthetic generator and the header check all use.

## Where files live and how they are checked

| Source | Stored at | In the repository | Checksum in `data/sources.lock.json` |
|---|---|---|---|
| EUROCONTROL airport traffic, 2018 to 2022 | `data/reference/eurocontrol/airport_traffic_<year>.csv.gz` | Yes, 5 files | sha256 of the uncompressed bytes |
| EUROCONTROL airport arrival ATFM delay, 2019 to 2022 | `data/reference/eurocontrol/apt_dly_<year>.csv.bz2` | Yes, 4 files, as downloaded | sha256 of the file |
| METAR observations, 25 stations | `data/reference/metar/<ICAO>_2019_2022.csv.gz` | Yes, 25 files | sha256 of the uncompressed bytes |
| OurAirports `airports.csv` | `data/reference/ourairports/airports.csv.gz` | Yes, 1 file | sha256 of the uncompressed bytes, plus the upstream commit |
| OpenSky flight list, 48 monthly files | `data/raw/flights/` | No, local only | md5 published by Zenodo |

The lock lists every file with its download address, size, checksum and row count. A file that is absent from the lock is refused, and a file whose bytes differ from the lock stops the run. Files stored with gzip were compressed by this project with no name and no timestamp in the header. Their checksum covers the content, because gzip output differs between zlib builds while the content does not. Decompressing any of them gives the bytes the publisher served on 2026-12-24.

`uv run headwind ingest --tier official --verify` hashes the 35 reference files again, rebuilds the Parquet copies under `data/bronze/` when an input changed, and prints the coverage report quoted below.

## EUROCONTROL airport traffic

- Address: `https://www.eurocontrol.int/performance/data/download/csv/airport_traffic_<year>.csv`. One file per year, one row per airport and day.
- 13 columns. `FLT_DATE` is written `2019-01-01` and `MONTH_NUM` is zero-padded text (`01`).
- `FLT_DEP_1`, `FLT_ARR_1`, `FLT_TOT_1` are Network Manager counts of IFR departures, arrivals and their sum. They are filled on every row, and the total equals departures plus arrivals on every row. The `_2` columns are airport operator counts and are empty on 68% of rows, so this project reads the `_1` columns only.
- Rows per year: 113,466 (2018), 113,975 (2019), 107,055 (2020), 113,194 (2021), 114,097 (2022), for 327 to 331 airports in 42 states.
- An airport-day without traffic has no row. Paris Orly has 348 rows in 2020: 18 days of its closure have none. A missing day means zero movements.
- The 2022 file holds one exact duplicate row (Antwerp, EBAW, 2022-01-01, written twice with the same counts). It is kept in the stored file and removed when the file is read into the model.
- `APT_NAME` is a label and can change between years (Tel Aviv, LLBG, has two spellings). `APT_ICAO` is the key.
- State names are UTF-8 text and include `Türkiye`, `Czech Republic` and `Republic of North Macedonia`.

## EUROCONTROL airport arrival ATFM delay

- Address: `https://www.eurocontrol.int/performance/data/download/csv/apt_dly_<year>.csv.bz2`. One file per year, one row per airport and day, 99,813 (2019), 93,545 (2020), 99,392 (2021) and 100,163 (2022) rows for 289 to 291 airports.
- 28 columns. This family writes two columns differently from the traffic family: `FLT_DATE` is `2019-01-01T00:00:00Z` (the date is its first 10 characters, and the time part is always `T00:00:00Z`) and `MONTH_NUM` is an unpadded number (`1`).
- `DLY_APT_ARR_1` is the total of delay minutes. Sixteen columns split it by cause code (`A`, `C`, `D`, `E`, `G`, `I`, `M`, `N`, `O`, `P`, `R`, `S`, `T`, `V`, `W`, `NA`). Weather is `W` and de-icing is `D`, which the dictionary groups together as "AD Weather". `FLT_ARR_1_DLY` and `FLT_ARR_1_DLY_15` count delayed arrivals.
- `ATFM_VERSION` is `v2` on every row of the four files. Version 2 is the delay computation in use since 4 April 2016, without post-operations adjustments ([method note](https://ansperformance.eu/methodology/atfm-delay-calculation/)).
- `FLT_ARR_1` equals the arrivals of the traffic file on every airport-day present in both.

### What the delay measures

From the [data dictionary of the dataset](https://ansperformance.eu/reference/dataset/airport-arrival-atfm-delay/), read on 2026-12-24:

> The Airport Arrival ATFM Delay provides an indication of ATFM delays on the ground due to constraints at airports.

> Aircraft expected to arrive during a period of congestion are given ATFM delay at their departure airport, under the authority of the Network Manager, in order to regulate the flow of traffic into the constrained downstream en route sector or airport, thus ensuring safety.

> The reason for the regulation is indicated by the responsible FMP. The delay is attributed to the most constraining ATC unit.

The same page defines the columns: `FLT_ARR_1` is the "Number of arrivals (based on activated flight plans submitted to NM)", `DLY_APT_ARR_1` is "Minutes of airport arrival ATFM delay", and `DLY_APT_ARR_W_1` is "Minutes of airport arrival ATFM delay with delay code W - Weather".

The portal defines [ATFM delay](https://ansperformance.eu/definition/atfm-delay/) as:

> The duration between the last take-off time requested by the aircraft operator and the take-off slot allocated by the Network Manager following a regulation communicated by the FMP, in relation to an airport (airport delay) or sector (en-route delay) location.

So the delay is minutes held on the ground at the departure airport, attributed to the arrival airport that asked for the regulation. It is a ground measure. The site calls it ground delay: the minutes a flight is held at its origin because of the arrival airport.

### Empty delay cells

The dictionary does not say what an empty delay cell means. Its example row shows `0` for causes without delay on a day that has delay, and says nothing about days without any. The reading used here, empty means zero minutes, rests on the definition above and on how the four files are written:

| Check on the four files, 392,913 airport-days | Rows |
|---|---:|
| Total delay cell empty | 372,093 |
| Total delay cell holds `0` | 974 |
| Total delay cell above 0 | 19,846 |
| Total empty while any cause cell or delayed-arrival count is filled | 0 |
| Total filled while any cause cell or the delayed-arrival count is empty | 0 |
| Total filled and different from the sum of the 16 cause cells | 0 |
| Total holds `0` while the delayed-arrival count is above 0 | 0 |
| Total empty on a day with arrivals | 366,473 |

An airport-day is either empty in all 19 delay cells or filled in all 19. Delay exists only under a regulation, so an empty row is a day on which no regulation produced a delay record for that airport, and a row of zeros is a day with a record and no delayed arrival. Both are zero minutes of delay. A day with arrivals and an empty delay row is the normal case (93% of airport-days), which rules out reading empty as "not reported".

The files are read with empty cells as NULL, and the staging model turns NULL into 0 on days with arrivals. Two airport-days hold a delay value with no arrivals. They stay as published.

## METAR observations (Iowa Environmental Mesonet)

- One request per station, sequential, with a pause between requests:
  `https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station=<ICAO>&data=vsby&data=wxcodes&data=gust&data=sknt&year1=2019&month1=1&day1=1&year2=2023&month2=1&day2=1&tz=Etc/UTC&format=onlycomma&latlon=no&missing=M&trace=T&direct=no&report_type=3&report_type=4`
- Report types 3 and 4 are routine and special reports. The end date is exclusive: the last report is 2022-12-31 23:55.
- Columns: `station`, `valid`, `vsby`, `wxcodes`, `gust`, `sknt`. `valid` is `2019-01-01 00:20`, with no zone, in UTC because the request sets `tz=Etc/UTC`.
- `M` marks a missing value. The archive also returns an empty `wxcodes` field on 469 reports, which means the same. Both are read as NULL.
- `vsby` is statute miles with two decimals. The 10 km cap of a METAR appears as `6.21` at every station, and no value is higher. About 80% to 97% of a station's reports sit at the cap. Metres are miles times 1,609.344, rounded to 50 m, so `0.93` is 1,500 m, `4.97` is 8,000 m and `6.21` is 10,000 m.
- `gust` and `sknt` are knots. A gust is reported on 2.4% of reports and is never below the mean wind. One report holds an impossible gust (214 kt at Athens on 2020-01-07). It is kept as published.
- `wxcodes` holds space-separated tokens. Each token is an optional prefix (`-` light, `+` heavy, `VC` in the vicinity) followed by two-letter codes with no separator: `-RA`, `+TSRA`, `-SHSN`, `VCTS`, `FZFG`, `-FZDZSN`. The files hold 175 distinct tokens. A thunderstorm at the station appears as `TS` alone or inside a token (`TSRA`, `-TSRA`, `+TSRA`, `TSGR`), and a thunderstorm in the vicinity always starts with `VC`. Snow appears as `SN` inside tokens such as `SN`, `-SN`, `+SN`, `SHSN`, `-RASN`, `SNRA`, and as drifting or blowing snow (`DRSN`, `BLSN`). The token rules of each weather class are fixed in `analysis/prereg.toml` under `[weather.tokens]`.
- 1,749,829 reports, 69,050 to 70,851 per station. Most stations report every 30 minutes (at :20 and :50, or at :00 and :30), and no station has two reports with the same time.
- Coverage: every station has a report in at least 99.6% of the hours of every year. No station-year is under 90%.

## OurAirports

- `airports.csv` from `https://github.com/davidmegginson/ourairports-data`, pinned to commit `43299cf4f504f743eca25bf0ba21758eea37ff1c`. Upstream rebuilds the file every night, so the address carries the commit.
- 19 columns, 86,598 rows, one per `ident`. Text fields are quoted, so the two-letter codes `"NA"` (North America, Namibia) are text and only an empty field is NULL.
- Used for `iata_code`, `municipality` and `elevation_ft`. All 25 study and reserve airports are present with an elevation. `municipality` is the administrative place, which is not always the city a reader expects (Milan Malpensa is `Ferno (VA)`, Brussels is `Zaventem`, Athens is `Spata-Artemida`).

## OpenSky flight list

- Zenodo record 7923702: 48 monthly files `flightlist_<first day>_<last day>.csv.gz`, January 2019 to December 2022, downloaded by each user and kept out of the repository.
- 16 columns. Timestamps are text such as `2020-03-31 03:29:15+00:00`. `day` is midnight UTC of the day of last contact. An empty field means missing.
- Three days have no row in the published files: 2021-03-14, 2021-05-31 and 2021-11-23. The file for May 2021 is named `flightlist_20210501_20210530.csv.gz` and ends on 2021-05-30. The March and November files keep their usual names and skip the day: no flight has its first or last contact on it, and the days before and after hold 61,000 to 91,000 rows each. The three days are listed in the seed `known_source_gaps.csv` and are excluded from the official denominator of the capture ratio. Ingest refuses a file with any other missing day, and a listed day that holds rows.
- Rows per month run from 842,905 (April 2020) to 3,270,106 (August 2022). The count of every month is stored in `data/sources.lock.json` after the first verified conversion, and a later conversion has to reproduce it.
- Only 9 of the 16 columns are written to Parquet: `callsign`, `icao24`, `origin`, `destination`, `firstseen`, `lastseen`, `day`, `altitude_1`, `altitude_2`. No row and no aircraft identifier leaves the local disk.

Coverage of the flight list differs by airport and year. The capture ratio (flight-list movements over official movements) is published per airport and month in `site/data/capture.json`. Palma (LEPA) is barely seen before September 2019: monthly ratios from January to August 2019 run from 0.0007 to 0.065, and the 2019 ratio is 0.22, the lowest airport-year of the 25. Palma is a reserve airport, used only in the top-25 check.

One dbt test of the full tier ends in a warning, and the run receipt counts it: `mart_capture_month_capture_ratio_within_band` expects a monthly ratio between 0.2 and 1.3. Nine airport-months fall below 0.2: those eight months of Palma, and Athens (LGAV) in January 2021 at 0.19. Both are reserve airports, outside every headline figure.

## Rows per layer

Counts of the full tier, built on 2026-12-24. The rows per year of the bronze, scoped and analysed layers are in the run receipt that `headwind full` writes to `site/receipts/run.json`.

| Layer | Table | Rows |
|---|---|---:|
| bronze | 48 flight months | 117,258,215 |
| staging | `stg_eurocontrol__airport_traffic` | 561,786 |
| staging | `stg_eurocontrol__airport_delay` | 392,913 |
| staging | `stg_iem__metar` | 1,749,829 |
| staging | `stg_ourairports__airports` | 86,598 |
| intermediate | `int_flights_touching_hubs` | 14,369,383 |
| intermediate | `int_flights_scoped` (one per flight, 881 repeated rows removed) | 14,368,502 |
| intermediate | `int_weather_hourly` | 876,600 |
| intermediate | `int_weather_daily` | 36,525 |
| marts | `mart_flights_at_hub` (one per flight and airport role) | 11,060,264 |
| marts | `mart_airport_day` | 36,525 |
| marts | `mart_airport_month` | 1,200 |
| marts | `mart_capture_month` | 1,200 |
| marts | `audit_arrival_funnel` | 1,800 |

`mart_flights_at_hub` holds 5,341,838 arrivals, of which 4,631,433 are at the 20 study airports, and 5,718,426 departures.
