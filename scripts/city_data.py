import os
import sys
import json
import time
from typing import List, Dict, Optional, Tuple

import requests
import pandas as pd
from tqdm import tqdm
from SPARQLWrapper import SPARQLWrapper, JSON
from meteostat import Stations, Normals
from dotenv import load_dotenv
from us import states as us_states

# Load environment variables
load_dotenv()

CENSUS_BASE = "https://api.census.gov/data"

# Defaults and config
ACS_YEAR = int(os.getenv("ACS_YEAR", "2023"))
CITIES_ENV = os.getenv("CITIES", "Seattle,WA;Austin,TX;New York,NY").split(";")
USAJOBS_EMAIL = os.getenv("USAJOBS_EMAIL", "")
EVENTBRITE_TOKEN = os.getenv("EVENTBRITE_TOKEN", "")
CRUNCHBASE_API_KEY = os.getenv("CRUNCHBASE_API_KEY", "")

OUTPUT_DIR = os.path.join(os.getcwd(), "outputs")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# -----------------------------
# Utilities
# -----------------------------

def parse_cities(cities_env_list: List[str]) -> List[Tuple[str, str]]:
    parsed: List[Tuple[str, str]] = []
    for entry in cities_env_list:
        entry = entry.strip()
        if not entry:
            continue
        if "," not in entry:
            continue
        city, state = entry.split(",", 1)
        parsed.append((city.strip(), state.strip()))
    return parsed


def census_get(url: str, params: Dict[str, str], retries: int = 3, sleep_s: float = 1.0) -> Optional[List[List[str]]]:
    for attempt in range(retries):
        try:
            resp = requests.get(url, params=params, timeout=30)
            if resp.status_code == 200:
                return resp.json()
            time.sleep(sleep_s)
        except Exception:
            time.sleep(sleep_s)
    return None


def fetch_census_variables(dataset: str) -> Dict[str, Dict]:
    # dataset example: f"{ACS_YEAR}/acs/acs1/subject"
    url = f"{CENSUS_BASE}/{dataset}/variables.json"
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    return data.get("variables", {})


def find_variable_code(variables: Dict[str, Dict], label_contains: str, predicate=lambda v: True) -> Optional[str]:
    label_contains_lower = label_contains.lower()
    for code, meta in variables.items():
        label = meta.get("label", "")
        if label_contains_lower in label.lower() and predicate(meta):
            return code
    return None


def get_place_geoid(city: str, state_abbr: str) -> Optional[str]:
    # Resolve state details
    st = us_states.lookup(state_abbr)
    if not st:
        return None
    state_fips = st.fips
    state_name = st.name

    # Limit to places within the state to reduce ambiguity and payload
    dataset = f"{ACS_YEAR}/acs/acs1/subject"
    params = {
        "get": "NAME",
        "for": "place:*",
        "in": f"state:{state_fips}",
    }
    data = census_get(f"{CENSUS_BASE}/{dataset}", params)
    if not data:
        return None
    rows = data[1:]

    target_city_lower = city.lower()
    target_state_suffix = f", {state_name}".lower()

    best_match_geoid: Optional[str] = None
    for row in rows:
        name = row[0]
        state_fips_val = row[-2]
        place_fips = row[-1]
        # Typical NAME: "Seattle city, Washington" or "Austin city, Texas"
        name_lower = name.lower()
        if target_city_lower in name_lower and name_lower.endswith(target_state_suffix):
            best_match_geoid = f"{state_fips_val}{place_fips}"
            # Prefer exact prefix match on city name
            if name_lower.startswith(target_city_lower):
                break
    return best_match_geoid


def fetch_acs_place_metrics(geoid_state_place: str) -> Dict[str, Optional[float]]:
    # Collect:
    # - population (B01003_001E)
    # - percent age 25-34 (S0101 percent label)
    # - median rent 1-bedroom (B25031 !!1 bedroom)
    # - transit usage percent (S0801 Public transportation)
    # - walk to work percent (S0801 Walked)

    results: Dict[str, Optional[float]] = {
        "population": None,
        "pct_age_25_34": None,
        "median_rent_1br": None,
        "pct_commute_public_transit": None,
        "pct_commute_walked": None,
        "unemployment_rate_overall": None,
        "pct_employed_comp_math": None,
    }

    # Population and rent from detailed tables (acs1)
    dataset_detail = f"{ACS_YEAR}/acs/acs1"
    variables_detail = fetch_census_variables(dataset_detail)
    pop_var = "B01003_001E"
    rent_1br_var = None
    # Find 1-bedroom median rent variable in B25031
    for code, meta in variables_detail.items():
        if code.startswith("B25031_") and meta.get("label") and "Median gross rent" in meta["label"]:
            if "1 bedroom" in meta["label"].lower():
                rent_1br_var = code
                break

    # Unemployment overall from S2301? Or acs1/subject has unemployment rate
    dataset_subject = f"{ACS_YEAR}/acs/acs1/subject"
    variables_subject = fetch_census_variables(dataset_subject)

    # percent age 25 to 34
    age_pct_var = find_variable_code(
        variables_subject,
        "AGE 25 TO 34 YEARS!!Percent",
        predicate=lambda m: m.get("concept", "").startswith("AGE")
    )

    # commuting - public transportation and walked
    public_transit_pct_var = find_variable_code(
        variables_subject,
        "Public transportation (excluding taxicab)!!Percent",
        predicate=lambda m: "COMMUTING" in m.get("concept", "")
    )
    walked_pct_var = find_variable_code(
        variables_subject,
        "Walked!!Percent",
        predicate=lambda m: "COMMUTING" in m.get("concept", "")
    )

    # unemployment rate overall (percent)
    unemployment_pct_var = find_variable_code(
        variables_subject,
        "Unemployment rate!!Estimate Percent",
        predicate=lambda m: "EMPLOYMENT STATUS" in m.get("concept", "") or "EMPLOYMENT" in m.get("concept", "")
    )

    # occupation share: Computer and mathematical occupations
    occ_pct_var = find_variable_code(
        variables_subject,
        "Computer and mathematical occupations!!Estimate Percent",
        predicate=lambda m: m.get("concept", "").startswith("OCCUPATION")
    )

    # Build queries
    # detail
    get_vars_detail = [pop_var]
    if rent_1br_var:
        get_vars_detail.append(rent_1br_var)
    params_detail = {
        "get": ",".join(["NAME"] + get_vars_detail),
        "for": f"place:{geoid_state_place[-5:]}",
        "in": f"state:{geoid_state_place[:2]}",
    }
    data_detail = census_get(f"{CENSUS_BASE}/{dataset_detail}", params_detail)
    if data_detail and len(data_detail) > 1:
        header = data_detail[0]
        values = data_detail[1]
        hdr_index = {h: i for i, h in enumerate(header)}
        try:
            results["population"] = float(values[hdr_index.get(pop_var)])
        except Exception:
            pass
        if rent_1br_var:
            try:
                results["median_rent_1br"] = float(values[hdr_index.get(rent_1br_var)])
            except Exception:
                pass

    # subject
    get_vars_subject = []
    mapping = {
        "pct_age_25_34": age_pct_var,
        "pct_commute_public_transit": public_transit_pct_var,
        "pct_commute_walked": walked_pct_var,
        "unemployment_rate_overall": unemployment_pct_var,
        "pct_employed_comp_math": occ_pct_var,
    }
    for key, var in mapping.items():
        if var:
            get_vars_subject.append(var)
    if get_vars_subject:
        params_subject = {
            "get": ",".join(["NAME"] + get_vars_subject),
            "for": f"place:{geoid_state_place[-5:]}",
            "in": f"state:{geoid_state_place[:2]}",
        }
        data_subject = census_get(f"{CENSUS_BASE}/{dataset_subject}", params_subject)
        if data_subject and len(data_subject) > 1:
            header = data_subject[0]
            values = data_subject[1]
            hdr_index = {h: i for i, h in enumerate(header)}
            for key, var in mapping.items():
                if not var:
                    continue
                try:
                    results[key] = float(values[hdr_index.get(var)])
                except Exception:
                    pass

    return results


# -----------------------------
# Wikidata helpers
# -----------------------------

WIKIDATA_ENDPOINT = "https://query.wikidata.org/sparql"


def sparql_query(query: str) -> List[Dict]:
    sparql = SPARQLWrapper(WIKIDATA_ENDPOINT, agent="city-metrics-script/1.0")
    sparql.setQuery(query)
    sparql.setReturnFormat(JSON)
    results = sparql.query().convert()
    return results["results"]["bindings"]


def get_city_qid_and_coords(city: str, state_abbr: str) -> Optional[Tuple[str, float, float]]:
    st = us_states.lookup(state_abbr)
    if not st:
        return None
    state_name = st.name
    query = """
    SELECT ?city ?cityLabel ?coord WHERE {
      ?city rdfs:label "%s"@en.
      ?city wdt:P31/wdt:P279* wd:Q515.  # instance of city or subclass
      ?city wdt:P131 ?state.
      ?state rdfs:label "%s"@en.
      ?city wdt:P625 ?coord.
      SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
    } LIMIT 5
    """ % (city, state_name)
    try:
        rows = sparql_query(query)
        if not rows:
            return None
        row = rows[0]
        qid = row["city"]["value"].split("/")[-1]
        coord_lit = row["coord"]["value"]
        # coord_lit like: "Point(-122.3301 47.6038)"
        lat = lon = None
        if coord_lit.startswith("Point(") and coord_lit.endswith(")"):
            lonlat = coord_lit[6:-1].strip().split()
            if len(lonlat) == 2:
                lon = float(lonlat[0])
                lat = float(lonlat[1])
        if lat is None or lon is None:
            return None
        return qid, lat, lon
    except Exception:
        return None


def count_cultural_amenities(city_qid: str) -> Dict[str, int]:
    # Count museums and theaters within administrative entity
    metrics = {"museums": 0, "theatres": 0}
    queries = {
        "museums": """
            SELECT (COUNT(?item) AS ?count) WHERE {
              ?item wdt:P31/wdt:P279* wd:Q33506.  # museum
              ?item wdt:P131* wd:%s.
            }
        """ % city_qid,
        "theatres": """
            SELECT (COUNT(?item) AS ?count) WHERE {
              ?item wdt:P31/wdt:P279* wd:Q24354.  # theatre building
              ?item wdt:P131* wd:%s.
            }
        """ % city_qid,
    }
    for key, q in queries.items():
        try:
            rows = sparql_query(q)
            if rows:
                metrics[key] = int(float(rows[0]["count"]["value"]))
        except Exception:
            pass
    return metrics


def count_tech_hq_in_city(city_qid: str) -> int:
    # Companies with industry tech/software and HQ in the city
    query = """
    SELECT (COUNT(DISTINCT ?org) AS ?count) WHERE {
      VALUES ?industry { wd:Q11661 wd:Q79913 wd:Q14881350 wd:Q170384 }
      ?org wdt:P31/wdt:P279* wd:Q4830453.  # organization/company
      ?org wdt:P452 ?industry.
      ?org wdt:P159/wdt:P131* wd:%s.  # HQ located in city
    }
    """ % city_qid
    try:
        rows = sparql_query(query)
        if rows:
            return int(float(rows[0]["count"]["value"]))
    except Exception:
        pass
    return 0


def check_major_employer_presence(city_qid: str) -> Dict[str, bool]:
    # Check if major tech employers have an office or campus in the city
    # We look for offices (Q43229), campuses/branches located in the city and owned by the company
    companies = {
        "Google": "Q95",
        "Amazon": "Q3884",
        "Microsoft": "Q2283",
        "Meta": "Q380",
        "Apple": "Q312",
    }
    presence: Dict[str, bool] = {k: False for k in companies.keys()}
    for name, qid in companies.items():
        query = """
        ASK WHERE {
          VALUES ?company { wd:%s }
          {
            ?facility wdt:P31/wdt:P279* wd:Q43229.  # office building
            ?facility wdt:P131* wd:%s.
            ?facility wdt:P127 ?company.           # owned by company
          } UNION {
            ?facility wdt:P131* wd:%s.
            ?facility wdt:P159 ?city.              # facility HQ in city
            ?facility wdt:P127 ?company.
          }
        }
        """ % (qid, city_qid, city_qid)
        try:
            sparql = SPARQLWrapper(WIKIDATA_ENDPOINT, agent="city-metrics-script/1.0")
            sparql.setQuery(query)
            sparql.setReturnFormat(JSON)
            res = sparql.query().convert()
            presence[name] = bool(res.get("boolean", False))
        except Exception:
            presence[name] = False
    return presence


# -----------------------------
# Weather via Meteostat
# -----------------------------

def get_climate_normals(lat: float, lon: float) -> Dict[str, Optional[float]]:
    try:
        stations = Stations().nearby(lat, lon)
        station = stations.fetch(1)
        if station.empty:
            return {"tavg_c": None, "precip_mm": None}
        station_id = station.index[0]
        normals = Normals(station_id, start=1991, end=2020).fetch()
        if normals.empty:
            return {"tavg_c": None, "precip_mm": None}
        tavg_c = float(normals["tavg"].mean()) if "tavg" in normals else None
        prcp_mm = float(normals["prcp"].sum()) if "prcp" in normals else None
        return {"tavg_c": tavg_c, "precip_mm": prcp_mm}
    except Exception:
        return {"tavg_c": None, "precip_mm": None}


# -----------------------------
# Optional: USAJOBS entry-level postings (federal only)
# -----------------------------

def count_usajobs_entry_level(city: str, state_abbr: str) -> Optional[int]:
    if not USAJOBS_EMAIL:
        return None
    base = "https://data.usajobs.gov/api/search"
    params = {
        "Keyword": "(software OR data OR product) AND (entry OR junior OR intern)",
        "LocationName": f"{city}, {state_abbr}",
        "ResultsPerPage": 1,
    }
    headers = {"User-Agent": USAJOBS_EMAIL}
    try:
        resp = requests.get(base, params=params, headers=headers, timeout=30)
        if resp.status_code != 200:
            return None
        data = resp.json()
        total = int(data.get("SearchResult", {}).get("SearchResultCountAll", 0))
        return total
    except Exception:
        return None


# -----------------------------
# Optional: Eventbrite tech events per year
# -----------------------------

def count_eventbrite_tech_events(city: str, state_abbr: str) -> Optional[int]:
    if not EVENTBRITE_TOKEN:
        return None
    url = "https://www.eventbriteapi.com/v3/events/search/"
    headers = {"Authorization": f"Bearer {EVENTBRITE_TOKEN}"}
    params = {
        "q": "tech OR software OR data OR startup",
        "location.address": f"{city}, {state_abbr}",
        "start_date.range_start": f"{pd.Timestamp.today().year}-01-01T00:00:00Z",
        "start_date.range_end": f"{pd.Timestamp.today().year}-12-31T23:59:59Z",
        "page": 1,
    }
    try:
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return int(data.get("pagination", {}).get("object_count", 0))
    except Exception:
        return None


# -----------------------------
# BEA RPP at state-level as COL proxy
# -----------------------------

def fetch_bea_state_rpp_latest() -> Optional[pd.DataFrame]:
    # Use BEA static CSV for Regional Price Parities by state (annual index, U.S.=100)
    # Attempt to fetch from BEA API download endpoint for RPP at state level, else fallback to NIPA tables
    # We fetch a pre-published CSV maintained by BEA at apps.bea.gov (non-API)
    urls = [
        # State-level RPP, all items, latest years
        "https://apps.bea.gov/regional/zip/RPP_SA.csv",
        # Alternate mirror or future-proofing can be added here
    ]
    for url in urls:
        try:
            resp = requests.get(url, timeout=60)
            if resp.status_code == 200 and resp.content:
                from io import BytesIO
                df = pd.read_csv(BytesIO(resp.content))
                # Expect columns: GeoName, GeoFIPS, Region, TableName, LineCode, IndustryClassification, IndustryId, Description, Unit, 2008, ..., 2023
                # Filter for 'All items RPP'
                df = df[df["Description"].str.contains("All items RPP", case=False, na=False)]
                # Keep last available year column
                year_cols = [c for c in df.columns if c.isdigit()]
                if not year_cols:
                    continue
                last_year = sorted(year_cols)[-1]
                df = df[["GeoName", "GeoFIPS", last_year]].rename(columns={last_year: "RPP"})
                df["state_name"] = df["GeoName"].str.replace(" State RPP", "", regex=False)
                return df[["state_name", "RPP"]].reset_index(drop=True)
        except Exception:
            continue
    return None


STATE_RPP_DF_CACHE: Optional[pd.DataFrame] = None


def get_state_rpp(state_abbr: str) -> Optional[float]:
    global STATE_RPP_DF_CACHE
    if STATE_RPP_DF_CACHE is None:
        STATE_RPP_DF_CACHE = fetch_bea_state_rpp_latest()
    if STATE_RPP_DF_CACHE is None:
        return None
    # Map abbr to name via USPS
    from us import states
    st = states.lookup(state_abbr)
    if not st:
        return None
    name = st.name
    row = STATE_RPP_DF_CACHE[STATE_RPP_DF_CACHE["state_name"].str.lower() == name.lower()]
    if row.empty:
        return None
    return float(row.iloc[0]["RPP"]) if not pd.isna(row.iloc[0]["RPP"]) else None


# -----------------------------
# Main aggregation
# -----------------------------

def collect_city_record(city: str, state_abbr: str) -> Dict:
    record: Dict = {
        "city": city,
        "state": state_abbr,
        "population": None,
        "pct_age_25_34": None,
        "median_rent_1br": None,
        "pct_commute_public_transit": None,
        "pct_commute_walked": None,
        "unemployment_rate_overall": None,
        "pct_employed_comp_math": None,
        "state_rpp_index": None,
        "avg_temp_c_1991_2020": None,
        "annual_precip_mm_1991_2020": None,
        "museums": None,
        "theatres": None,
        "tech_hq_count": None,
        "major_tech_presence_google": None,
        "major_tech_presence_amazon": None,
        "major_tech_presence_microsoft": None,
        "major_tech_presence_meta": None,
        "major_tech_presence_apple": None,
        "usajobs_entry_level_postings": None,
        "eventbrite_tech_events_year": None,
    }

    # GeoID for place
    geoid = get_place_geoid(city, state_abbr)
    if geoid:
        acs_metrics = fetch_acs_place_metrics(geoid)
        record.update(acs_metrics)

    # State RPP
    record["state_rpp_index"] = get_state_rpp(state_abbr)

    # Wikidata QID + coords
    city_info = get_city_qid_and_coords(city, state_abbr)
    if city_info:
        qid, lat, lon = city_info
        # Weather
        climate = get_climate_normals(lat, lon)
        record["avg_temp_c_1991_2020"] = climate.get("tavg_c")
        record["annual_precip_mm_1991_2020"] = climate.get("precip_mm")
        # Cultural amenities
        cult = count_cultural_amenities(qid)
        record.update(cult)
        # Tech HQ count
        record["tech_hq_count"] = count_tech_hq_in_city(qid)
        # Major employers presence
        presence = check_major_employer_presence(qid)
        record["major_tech_presence_google"] = presence.get("Google")
        record["major_tech_presence_amazon"] = presence.get("Amazon")
        record["major_tech_presence_microsoft"] = presence.get("Microsoft")
        record["major_tech_presence_meta"] = presence.get("Meta")
        record["major_tech_presence_apple"] = presence.get("Apple")

    # Optional APIs
    record["usajobs_entry_level_postings"] = count_usajobs_entry_level(city, state_abbr)
    record["eventbrite_tech_events_year"] = count_eventbrite_tech_events(city, state_abbr)

    return record


def main():
    cities = parse_cities(CITIES_ENV)
    if not cities:
        print("No cities configured. Set CITIES in environment.")
        sys.exit(1)

    records: List[Dict] = []
    for city, state in tqdm(cities, desc="Collecting city metrics"):
        rec = collect_city_record(city, state)
        records.append(rec)

    df = pd.DataFrame(records)
    out_csv = os.path.join(OUTPUT_DIR, f"city_metrics_{ACS_YEAR}.csv")
    df.to_csv(out_csv, index=False)
    print(f"Wrote {out_csv}")


if __name__ == "__main__":
    main()