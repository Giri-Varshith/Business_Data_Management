from google.cloud import bigquery
import pandas as pd

from src.bq.client import get_bq_client


QUERY_TEMPLATE = """
SELECT
  uid, brand, url, price, currency, image_url, collection, reference_code, life_span_date, life_span, price_before, price_difference, price_percent_change, price_changed
FROM `{project_id}.{dataset_id}.{table_id}`
WHERE brand = @brand
ORDER BY life_span_date DESC
LIMIT @limit
"""


QUERY_WITH_SALES = """
SELECT
  p.uid,
  p.reference_code,
  p.price,
  p.currency,
  p.collection,
  p.brand,
  p.url,
  p.image_url,
  p.life_span_date,
  p.life_span,
  p.price_before,
  p.price_difference,
  p.price_percent_change,
  p.price_changed,
  s.number_of_items_sold,
  s.total_sales,
  s.year_of_sale
FROM `{project_id}.{price_dataset}.{price_table}` p
LEFT JOIN `{project_id}.{sales_dataset}.{sales_table}` s
  ON p.reference_code = s.reference_code
  AND p.currency = s.currency
WHERE p.brand = @brand
ORDER BY p.life_span_date DESC
LIMIT @limit
"""


def fetch_prices(
    project_id: str,
    dataset_id: str,
    table_id: str,
    brand: str,
    limit: int = 10,
) -> pd.DataFrame:
    client = get_bq_client(project_id)

    query = QUERY_TEMPLATE.format(project_id=project_id, dataset_id=dataset_id, table_id=table_id)

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("brand", "STRING", brand),
            bigquery.ScalarQueryParameter("limit", "INT64", limit),
        ]
    )

    job = client.query(query, job_config=job_config)
    df = job.result().to_dataframe()
    return df


def fetch_prices_with_sales(
    project_id: str,
    price_dataset: str,
    price_table: str,
    sales_dataset: str,
    sales_table: str,
    brand: str,
    limit: int = 10,
) -> pd.DataFrame:
    """
    Fetch prices joined with sales data.
    
    Args:
        project_id: GCP project ID
        price_dataset: Dataset name for pricing table (e.g., "Rolex_Price_Monitoring")
        price_table: Table name for prices (e.g., "Price_2022")
        sales_dataset: Dataset name for sales table (e.g., "Rolex_fictitious_sales")
        sales_table: Table name for sales (e.g., "Sales")
        brand: Brand to filter by
        limit: Max rows to return
    
    Returns:
        DataFrame joined from prices and sales
    """
    client = get_bq_client(project_id)

    query = QUERY_WITH_SALES.format(
        project_id=project_id,
        price_dataset=price_dataset,
        price_table=price_table,
        sales_dataset=sales_dataset,
        sales_table=sales_table,
    )

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("brand", "STRING", brand),
            bigquery.ScalarQueryParameter("limit", "INT64", limit),
        ]
    )

    job = client.query(query, job_config=job_config)
    df = job.result().to_dataframe()
    return df