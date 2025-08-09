#!/usr/bin/env python3
import os
import sys
import time
from typing import List, Dict, Any

import pandas as pd
import numpy as np
import requests
from tqdm import tqdm

CENSUS_API_KEY = os.getenv("CENSUS_API_KEY", "")

# Helper: robust GET

def http_get_json(url: str, params: Dict[str, Any]) -> Any:
    for attempt in range(4):
        try:
            resp = requests.get(url, params=params, timeout=60)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            if attempt == 3:
                raise
            time.sleep(1.5 * (attempt + 1))


def fetch_pep_msa_population() -> pd.DataFrame:
    """ACS fallback for metro population: B01003_001E total population at MSA geography."""
    base = "https://api.census.gov/data/2022/acs/acs5"
    params = {
        "get": "NAME,B01003_001E",
        "for": "metropolitan statistical area/micropolitan statistical area:*",
    }
    if CENSUS_API_KEY:
        params["key"] = CENSUS_API_KEY
    data = http_get_json(base, params)
    df = pd.DataFrame(data[1:], columns=data[0])
    df.rename(columns={
        "metropolitan statistical area/micropolitan statistical area": "cbsa_code",
        "B01003_001E": "population"
    }, inplace=True)
    df["population"] = pd.to_numeric(df["population"], errors="coerce")
    return df[["cbsa_code", "NAME", "population"]].rename(columns={"NAME": "cbsa_name"})


def fetch_acs_age_25_34() -> pd.DataFrame:
    """ACS S0101 percent 25 to 34 years, 5-year estimates, MSA geography."""
    # S0101_C01_010E: Estimate!!Total!!AGE!!25 to 34 years (count)
    # S0101_C02_010E: Percent!!AGE!!25 to 34 years (percent of total population)
    base = "https://api.census.gov/data/2022/acs/acs5/subject"
    vars_ = ["NAME", "S0101_C02_010E"]
    params = {
        "get": ",".join(vars_),
        "for": "metropolitan statistical area/micropolitan statistical area:*",
    }
    if CENSUS_API_KEY:
        params["key"] = CENSUS_API_KEY
    data = http_get_json(base, params)
    df = pd.DataFrame(data[1:], columns=data[0])
    df.rename(columns={
        "metropolitan statistical area/micropolitan statistical area": "cbsa_code",
        "S0101_C02_010E": "pct_age_25_34"
    }, inplace=True)
    df["pct_age_25_34"] = pd.to_numeric(df["pct_age_25_34"], errors="coerce")
    return df[["cbsa_code", "NAME", "pct_age_25_34"]].rename(columns={"NAME": "cbsa_name"})


def fetch_acs_transit_share() -> pd.DataFrame:
    """ACS S0801 mode share: public transportation (excluding taxicab) for workers 16+ (percent)."""
    # S0801_C02_009E: Means of transportation to work!!Workers 16 years and over!!Car, truck, or van - drove alone (percent)
    # S0801_C02_015E: Public transportation (excluding taxicab) (percent)
    base = "https://api.census.gov/data/2022/acs/acs5/subject"
    vars_ = ["NAME", "S0801_C02_015E"]
    params = {
        "get": ",".join(vars_),
        "for": "metropolitan statistical area/micropolitan statistical area:*",
    }
    if CENSUS_API_KEY:
        params["key"] = CENSUS_API_KEY
    data = http_get_json(base, params)
    df = pd.DataFrame(data[1:], columns=data[0])
    df.rename(columns={
        "metropolitan statistical area/micropolitan statistical area": "cbsa_code",
        "S0801_C02_015E": "pct_transit_commute"
    }, inplace=True)
    df["pct_transit_commute"] = pd.to_numeric(df["pct_transit_commute"], errors="coerce")
    return df[["cbsa_code", "NAME", "pct_transit_commute"]].rename(columns={"NAME": "cbsa_name"})


def fetch_acs_rent_1br() -> pd.DataFrame:
    """Try ACS B25031 (1-bedroom median gross rent). If MSA unsupported, fall back to B25064 overall median gross rent."""
    base = "https://api.census.gov/data/2022/acs/acs5"
    params = {
        "get": "NAME,B25031_008E",
        "for": "metropolitan statistical area/micropolitan statistical area:*",
    }
    if CENSUS_API_KEY:
        params["key"] = CENSUS_API_KEY
    try:
        data = http_get_json(base, params)
        df = pd.DataFrame(data[1:], columns=data[0])
        df.rename(columns={
            "metropolitan statistical area/micropolitan statistical area": "cbsa_code",
            "B25031_008E": "median_rent_1br"
        }, inplace=True)
        df["median_rent_1br"] = pd.to_numeric(df["median_rent_1br"], errors="coerce")
        return df[["cbsa_code", "NAME", "median_rent_1br"]].rename(columns={"NAME": "cbsa_name"})
    except Exception:
        # Fallback to overall median gross rent
        params_fb = {
            "get": "NAME,B25064_001E",
            "for": "metropolitan statistical area/micropolitan statistical area:*",
        }
        if CENSUS_API_KEY:
            params_fb["key"] = CENSUS_API_KEY
        data = http_get_json(base, params_fb)
        df = pd.DataFrame(data[1:], columns=data[0])
        df.rename(columns={
            "metropolitan statistical area/micropolitan statistical area": "cbsa_code",
            "B25064_001E": "median_rent_overall"
        }, inplace=True)
        df["median_rent_overall"] = pd.to_numeric(df["median_rent_overall"], errors="coerce")
        # Use overall as proxy for 1BR when specific unavailable
        df["median_rent_1br"] = df["median_rent_overall"]
        return df[["cbsa_code", "NAME", "median_rent_1br"]].rename(columns={"NAME": "cbsa_name"})


def fetch_acs_computer_math_employed() -> pd.DataFrame:
    """ACS S2401 employment in Computer and Mathematical occupations (estimate, employed)."""
    # S2401_C01_001E total civilian employed population 16 years and over
    # S2401_C01_038E Estimate!!Employed Civilian!!Computer and mathematical occupations
    base = "https://api.census.gov/data/2022/acs/acs5/subject"
    vars_ = ["NAME", "S2401_C01_038E", "S2401_C01_001E"]
    params = {
        "get": ",".join(vars_),
        "for": "metropolitan statistical area/micropolitan statistical area:*",
    }
    if CENSUS_API_KEY:
        params["key"] = CENSUS_API_KEY
    data = http_get_json(base, params)
    df = pd.DataFrame(data[1:], columns=data[0])
    df.rename(columns={
        "metropolitan statistical area/micropolitan statistical area": "cbsa_code",
        "S2401_C01_038E": "employed_comp_math",
        "S2401_C01_001E": "employed_total"
    }, inplace=True)
    df["employed_comp_math"] = pd.to_numeric(df["employed_comp_math"], errors="coerce")
    df["employed_total"] = pd.to_numeric(df["employed_total"], errors="coerce")
    df["comp_math_share_employed_pct"] = (df["employed_comp_math"] / df["employed_total"]) * 100.0
    return df[["cbsa_code", "NAME", "employed_comp_math", "employed_total", "comp_math_share_employed_pct"]].rename(columns={"NAME": "cbsa_name"})


def fetch_bea_rpp_msa() -> pd.DataFrame:
    """Attempt to fetch BEA Regional Price Parities (RPP) for MSAs. If unreachable, return empty df."""
    # BEA provides CSV via API, but also XLSX static files. We'll try the API for table 'RPPALL' by MSA latest year.
    # BEA API may require an API key for heavy usage, but some calls work without.
    try:
        url = "https://apps.bea.gov/api/data/Regional/PriceIndexes?UserID=sample&method=GetData&datasetname=RPI&TableName=PRPP_MSA&LineCode=1&GeoFIPS=msa&Year=ALL"
        # Note: The above endpoint may change; if it fails, return empty.
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        js = resp.json()
        if "BEAAPI" not in js or "Results" not in js["BEAAPI"]:
            return pd.DataFrame()
        rows = js["BEAAPI"]["Results"].get("Data", [])
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        # Expected columns include GeoFIPS (CBSA code), GeoName, TimePeriod (year), DataValue (index)
        df = df.rename(columns={"GeoFIPS": "cbsa_code", "GeoName": "cbsa_name", "DataValue": "rpp_index", "TimePeriod": "year"})
        # Clean up cbsa_code to be numeric-like string without 'MSA'
        df["cbsa_code"] = df["cbsa_code"].str.extract(r"(\d+)")
        df["rpp_index"] = pd.to_numeric(df["rpp_index"], errors="coerce")
        df["year"] = pd.to_numeric(df["year"], errors="coerce")
        # Take latest year per CBSA
        df = df.sort_values(["cbsa_code", "year"]).dropna(subset=["cbsa_code"]) \
               .groupby("cbsa_code").tail(1)[["cbsa_code", "cbsa_name", "rpp_index", "year"]]
        return df
    except Exception:
        return pd.DataFrame()


def fetch_cbp_naics_counts() -> pd.DataFrame:
    """Fetch CBP establishments for NAICS 51 (Information) and 5415 (Computer Systems Design). Use latest MSA file via API if possible.
    If not available, return empty and mark as placeholder.
    """
    # The CBP API provides county/zip level; MSA endpoints are limited. We will skip if unavailable in API without heavy work.
    return pd.DataFrame()


def build_dataset() -> pd.DataFrame:
    pop = fetch_pep_msa_population()
    age = fetch_acs_age_25_34()
    transit = fetch_acs_transit_share()
    rent = fetch_acs_rent_1br()
    comp_math = fetch_acs_computer_math_employed()
    rpp = fetch_bea_rpp_msa()

    # Merge on cbsa_code
    dfs = [pop, age, transit, rent, comp_math]
    out = dfs[0]
    for df in dfs[1:]:
        out = out.merge(df.drop(columns=["cbsa_name"]), on="cbsa_code", how="left")
    if not rpp.empty:
        out = out.merge(rpp[["cbsa_code", "rpp_index", "year"]], on="cbsa_code", how="left")
    # Derived: simple composite indicators
    # Normalize select metrics for a rough score (higher better: transit, age 25-34 share, comp math share; lower better: rent)
    def normalize(series: pd.Series, invert: bool = False) -> pd.Series:
        s = series.copy()
        s = (s - s.min()) / (s.max() - s.min()) if s.max() != s.min() else 0
        if invert:
            s = 1 - s
        return s

    out["score_transit"] = normalize(out["pct_transit_commute"]) \
        if "pct_transit_commute" in out else np.nan
    out["score_young_adults"] = normalize(out["pct_age_25_34"]) \
        if "pct_age_25_34" in out else np.nan
    out["score_rent"] = normalize(out["median_rent_1br"], invert=True) \
        if "median_rent_1br" in out else np.nan
    out["score_comp_math_share"] = normalize(out["comp_math_share_employed_pct"]) \
        if "comp_math_share_employed_pct" in out else np.nan

    out["simple_opportunity_score"] = out[[
        "score_transit", "score_young_adults", "score_rent", "score_comp_math_share"
    ]].mean(axis=1, skipna=True)

    return out


def main():
    df = build_dataset()
    out_csv = os.path.join(os.getcwd(), "city_tech_landscape.csv")
    df.sort_values("simple_opportunity_score", ascending=False, inplace=True)
    df.to_csv(out_csv, index=False)
    print(f"Wrote {len(df)} rows to {out_csv}")
    # Show top 10
    cols_show = [
        "cbsa_code", "cbsa_name", "population", "pct_age_25_34", "pct_transit_commute",
        "median_rent_1br", "comp_math_share_employed_pct", "rpp_index", "simple_opportunity_score"
    ]
    existing_cols = [c for c in cols_show if c in df.columns]
    print(df[existing_cols].head(10))


if __name__ == "__main__":
    main()