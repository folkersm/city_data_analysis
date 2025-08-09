## City Tech & Livability Metrics (Open Data)

This project collects a set of city-level indicators from open sources and produces a CSV.

### Metrics
- Population (ACS B01003)
- Age 25–34 percent (ACS S0101)
- Median rent, 1-bedroom (ACS B25031)
- Commute share by public transportation and walking (ACS S0801)
- Unemployment rate overall (ACS Subject table)
- Share of employed in Computer & Mathematical occupations (ACS S2401)
- State-level Regional Price Parity index as a cost-of-living proxy (BEA RPP)
- Climate normals (1991–2020) for average temperature and annual precipitation (Meteostat)
- Cultural amenities: counts of museums and theatres (Wikidata)
- Number of tech companies headquartered in the city (Wikidata)
- Presence of major tech employers (Google, Amazon, Microsoft, Meta, Apple) via local facilities (Wikidata, best-effort)
- Optional: Entry-level tech job postings (USAJOBS; federal only)
- Optional: Tech events/year (Eventbrite)

Notes:
- Some requested metrics do not have comprehensive, free city-level datasets (e.g., unemployment rate specifically within the tech sector, exact public transportation quality score, startup/VC totals, general job postings). The script uses high-quality proxies and optional APIs where feasible.

### Setup

1. Create a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2. Copy `.env.example` to `.env` and edit values (optional tokens, city list):

```bash
cp .env.example .env
# edit .env
```

3. Run the script:

```bash
python scripts/city_data.py
```

Outputs will be written to `outputs/city_metrics_<ACS_YEAR>.csv`.

### Data sources
- US Census Bureau American Community Survey (ACS 1-year): `https://api.census.gov/`
- Bureau of Economic Analysis (BEA) State Regional Price Parities CSV: `https://apps.bea.gov/regional/zip/RPP_SA.csv`
- Wikidata SPARQL endpoint: `https://query.wikidata.org/`
- Meteostat (stations and climate normals): `https://meteostat.net/`
- Optional: USAJOBS API (`https://developer.usajobs.gov/`), Eventbrite API (`https://www.eventbrite.com/platform/`)

### Caveats
- City name matching and Wikidata entity resolution are best-effort; ambiguous names may require refining `CITIES` or adjusting queries.
- Wikidata coverage varies by location.
- ACS variables are discovered dynamically by label search; if Census labels change, variable matching may need minor updates.
