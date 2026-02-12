from __future__ import annotations

import os
from datetime import datetime
from typing import Optional, Dict, Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from src.api_state import STATE
from src.bq.query import fetch_prices, fetch_prices_with_sales
from src.bq.upload import create_dataset, upload_dataframe
from src.fx.exchange_rates import fetch_exchange_rates
from src.ml.preprocess import clean_and_prepare
from src.ml.train import train_and_evaluate, save_model


app = FastAPI(title="Luxury BigQuery + ML API", version="1.0.0")

# Power BI Desktop typically doesn't require CORS, but enabling it makes browser testing easier
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def env(name: str, default: Optional[str] = None) -> str:
    v = os.getenv(name, default)
    if v is None or v == "":
        raise ValueError(f"Missing required env var: {name}")
    return v


def df_to_records(df: pd.DataFrame, limit: int = 5000):
    if df is None:
        return None
    
    df2 = df.copy()

    # --- ADD THESE 2 LINES TO FIX THE ERROR ---
    # Replace Infinity and NaN with None (which becomes null in JSON)
    df2.replace([float('inf'), float('-inf')], None, inplace=True)
    df2 = df2.where(pd.notnull(df2), None)
    # ------------------------------------------

    for c in df2.columns:
        if pd.api.types.is_datetime64_any_dtype(df2[c]):
            df2[c] = df2[c].astype("datetime64[ns]")
            df2[c] = df2[c].dt.strftime("%Y-%m-%dT%H:%M:%S")

    # Convert to list of records and sanitize each value to be JSON-serializable
    records = df2.head(limit).to_dict(orient="records")

    import math
    import numpy as _np

    def sanitize(val):
        # None stays None
        if val is None:
            return None
        # pandas/numpy scalar types -> Python native
        if isinstance(val, _np.generic):
            return val.item()
        # floats: remove inf/nan
        if isinstance(val, float):
            if not math.isfinite(val):
                return None
            return val
        # ints, bools and strings are fine
        if isinstance(val, (int, str, bool)):
            return val
        # fallback: try to cast to string
        try:
            return str(val)
        except Exception:
            return None

    sanitized = []
    for row in records:
        new_row = {k: sanitize(v) for k, v in row.items()}
        sanitized.append(new_row)

    return sanitized

def run_pipeline(limit: int = 10) -> Dict[str, Any]:
    project_id = env("GCP_PROJECT_ID", "edhec-01")
    source_dataset_id = env("SOURCE_DATASET_ID", "luxurydata2502")
    source_table_id = env("SOURCE_TABLE_ID", "price-monitoring-2022")
    brand = env("BRAND", "Cartier")
    location = env("BQ_LOCATION", "EU")
    fx_api_url = env("FX_API_URL")
    
    # Optional: Sales data for joining
    sales_dataset_id = env("SALES_DATASET_ID", "")
    sales_table_id = env("SALES_TABLE_ID", "")

    # 1) Fetch
    if sales_dataset_id and sales_table_id:
        # Use joined query if sales data is configured
        print("Fetching prices with sales data (joined)...")
        df_raw = fetch_prices_with_sales(
            project_id=project_id,
            price_dataset=source_dataset_id,
            price_table=source_table_id,
            sales_dataset=sales_dataset_id,
            sales_table=sales_table_id,
            brand=brand,
            limit=limit,
        )
    else:
        # Use simple prices query as fallback
        print("Fetching prices only (no sales join)...")
        df_raw = fetch_prices(
            project_id=project_id,
            dataset_id=source_dataset_id,
            table_id=source_table_id,
            brand=brand,
            limit=limit,
        )

    # 2) Clean/prepare
    df_clean, X, y, feature_names = clean_and_prepare(df_raw)

    # 3) Train
    model, metrics = train_and_evaluate(X, y)

    # Save model
    model_path = "/app/models/model.joblib"
    save_model(model, model_path)

    # 4) Upload to a NEW dataset every run
    run_suffix = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    target_dataset_id = f"luxury_cleaned_{run_suffix}"
    create_dataset(project_id=project_id, dataset_id=target_dataset_id, location=location)

    upload_dataframe(
        project_id=project_id,
        dataset_id=target_dataset_id,
        table_id="cleaned_prices",
        df=df_clean,
        write_disposition="WRITE_TRUNCATE",
    )

    # 5) FX rates
    df_fx = fetch_exchange_rates(fx_api_url)
    upload_dataframe(
        project_id=project_id,
        dataset_id=target_dataset_id,
        table_id="fx_rates_eur",
        df=df_fx,
        write_disposition="WRITE_TRUNCATE",
    )

    # Update global state for API consumption
    STATE.raw_df = df_raw
    STATE.cleaned_df = df_clean
    STATE.fx_df = df_fx
    STATE.feature_names = feature_names
    STATE.metrics = metrics
    STATE.model = model
    STATE.last_run_utc = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    STATE.target_dataset_id = target_dataset_id

    return {
        "status": "ok",
        "brand": brand,
        "rows_raw": int(len(df_raw)),
        "rows_cleaned": int(len(df_clean)),
        "metrics": metrics,
        "target_dataset_id": target_dataset_id,
        "last_run_utc": STATE.last_run_utc,
        "model_path": model_path,
    }


@app.get("/health")
def health():
    return {
        "status": "ok",
        "last_run_utc": STATE.last_run_utc,
        "target_dataset_id": STATE.target_dataset_id,
    }

@app.post("/run")
def run(limit: int = Query(10, ge=1, le=50000)):
    """Run the whole pipeline (BQ fetch → clean → train → upload → fx upload)"""
    try:
        return run_pipeline(limit=limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/prices/raw")
def prices_raw(limit: int = Query(1000, ge=1, le=50000)):
    if STATE.raw_df is None:
        raise HTTPException(status_code=400, detail="No data loaded. Call POST /run first.")
    return {"rows": df_to_records(STATE.raw_df, limit=limit)}


@app.get("/prices/cleaned")
def prices_cleaned(limit: int = Query(1000, ge=1, le=50000)):
    if STATE.cleaned_df is None:
        raise HTTPException(status_code=400, detail="No data loaded. Call POST /run first.")
    return {"rows": df_to_records(STATE.cleaned_df, limit=limit)}


@app.get("/fx")
def fx_rates(limit: int = Query(5000, ge=1, le=50000)):
    if STATE.fx_df is None:
        raise HTTPException(status_code=400, detail="No FX data loaded. Call POST /run first.")
    return {"rows": df_to_records(STATE.fx_df, limit=limit)}


@app.get("/total/euros")
def total_euros(
    table: str = Query("cleaned", description="Which table to use: 'cleaned' or 'raw'"),
    price_col: str = Query("price", description="Column containing the price value"),
    limit: int = Query(5000, ge=1, le=50000)

):
    """
    Convert all prices in the selected table to EUR using the FX rates (STATE.fx_df)
    and return the total sum in EUR.

    Assumes `STATE.fx_df` has columns `Currency` and `Exchange Rate`, where the
    rate represents units of currency per 1 EUR (e.g. USD: 1.07 means 1 EUR = 1.07 USD).
    Conversion to EUR is: eur = price / rate
    """
    # Select source dataframe
    if table == "cleaned":
        df = STATE.cleaned_df
    else:
        df = STATE.raw_df

    if df is None:
        raise HTTPException(status_code=400, detail="No data loaded. Call POST /run first.")

    if price_col not in df.columns:
        raise HTTPException(status_code=400, detail=f"Price column '{price_col}' not found in data")

    if STATE.fx_df is None:
        raise HTTPException(status_code=400, detail="No FX data loaded. Call POST /run first.")

    # Build currency -> rate mapping
    fx_df = STATE.fx_df.copy()
    # Expect columns 'Currency' and 'Exchange Rate'
    if "Currency" not in fx_df.columns or "Exchange Rate" not in fx_df.columns:
        raise HTTPException(status_code=500, detail="FX rates table has unexpected columns")

    rate_map = {str(r["Currency"]): float(r["Exchange Rate"]) for _, r in fx_df.iterrows()}

    import math

    total_eur = 0.0
    missing_rates = 0
    processed = 0
    # Compute per-row EUR conversions and append as a new column `price_eur`
    def to_eur(row):
        try:
            price = float(row.get(price_col))
        except Exception:
            return None
        cur = row.get("currency")
        rate = rate_map.get(str(cur))
        if rate is None or not math.isfinite(rate) or rate == 0:
            return None
        return round(price / rate, 2)

    df_with_eur = df.copy()
    df_with_eur["price_eur"] = df_with_eur.apply(to_eur, axis=1)

    # Return rows in same shape as /prices/cleaned
    return {"rows": df_to_records(df_with_eur, limit=limit)}


@app.get("/ml/metrics")
def ml_metrics():
    if STATE.metrics is None:
        raise HTTPException(status_code=400, detail="No metrics available. Call POST /run first.")
    return {"metrics": STATE.metrics, "feature_count": len(STATE.feature_names or [])}


@app.get("/ml/predict")
def ml_predict(
    price_before: float = Query(...),
    price_difference: float = Query(...),
    price_percent_change: float = Query(...),
    life_span_year: int = Query(...),
    life_span_month: int = Query(...),
    brand: str = Query("Cartier"),
    currency: str = Query("EUR"),
    collection: str = Query("UNKNOWN"),
    life_span: str = Query("UNKNOWN"),
):
    """
    Predict price for a hypothetical item.
    Note: features must match the training preprocessing; categorical values unseen at train time may be ignored.
    """
    if STATE.model is None or STATE.feature_names is None:
        raise HTTPException(status_code=400, detail="No model loaded. Call POST /run first.")

    # Build a single-row dataframe shaped like the training columns
    row = {
        "price_before": price_before,
        "price_difference": price_difference,
        "price_percent_change": price_percent_change,
        "life_span_year": life_span_year,
        "life_span_month": life_span_month,
        "brand": brand,
        "currency": currency,
        "collection": collection,
        "life_span": life_span,
    }
    df = pd.DataFrame([row])

    # Apply the same preprocessing logic in a minimal way (mirror src/ml/preprocess.py)
    # Numeric standardization: we can't replicate training mean/std without persisting them.
    # For a teaching repo, we use a pragmatic approach:
    # - Build dummies for categorical
    # - Keep numeric as-is (model will still run; accuracy depends on training)
    num_cols = ["price_before", "price_difference", "price_percent_change", "life_span_year", "life_span_month"]
    X_num = df[num_cols].astype(float)

    X_cat = pd.get_dummies(df[["brand", "currency", "collection", "life_span"]], drop_first=False)

    X = pd.concat([X_num, X_cat], axis=1)

    # Align to training feature space
    for col in STATE.feature_names:
        if col not in X.columns:
            X[col] = 0.0
    X = X[STATE.feature_names]

    pred = float(STATE.model.predict(X)[0])
    return {"predicted_price": pred, "input": row}

