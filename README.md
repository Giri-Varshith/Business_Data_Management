# Luxury BigQuery → ML Pipeline (Docker)

Coursework from the Business Data Management module at EDHEC, February 2026: a luxury-watch pricing pipeline from BigQuery to Power BI.

This repository shows an end‑to‑end **Dockerized** pipeline that:

1. **Authenticates with BigQuery** using a **Service Account JSON key mounted into the container**.
2. **Queries** luxury price data and sales data from BigQuery.
3. **Cleans + normalizes + splits** data for machine learning.
4. **Trains an ML model** to predict price based on features like `brand` and `collection`.
5. **Creates a merged BigQuery dataset** that combines the sales table with the price table.
6.  **Creates a new BigQuery dataset** on every run to store cleaned data and live FX rates.
7.  **Exposes a FastAPI service** to serve data and predictions to tools like **Power BI**.

---

## Getting Started

Follow these steps to set up and run the environment locally.

### 1) Clone the repository
```bash
git clone https://github.com/Giri-Varshith/Business_Data_Management.git
cd Business_Data_Management
```
### 2) Configure environment variables
Copy the example configuration file:

**Mac/Linux:**
```bash
cp .env.example .env
Windows (PowerShell):
```
**PowerShell**
```bash
copy .env.example .env
```

### 3) Fill the .env file
Open `.env` and replace the placeholder values with your own:

- ExchangeRate API key

- Google Cloud project ID (in case a copy is made to your personal project)

- Dataset/table names (if different)

### 4) Create a Google Cloud Service Account
Open **Google Cloud Console**.

Go to **IAM & Admin → Service Accounts**.

Create a new service account and grant the **BigQuery Admin** (or Data Editor/Viewer) role.

Generate and download a **JSON key**.

### 5) Place the key in the project
Create a folder named `secrets/` and move your JSON file there.

```bash
mkdir secrets
# Move your downloaded file here and rename to 'bq-sa.json'
mv path/to/your-key.json secrets/bq-sa.json
```

**Update your** `.env file` to point to this path inside the container:

```bash
GOOGLE_APPLICATION_CREDENTIALS=/secrets/bq-sa.json
```

## Running the Pipeline

Docker compose down to close any open containers.

```bash
docker compose down
docker compose up --build
```

The system will start two main components:

1. **The API Service**: Available at `http://localhost:18000`

2. **The Pipeline Orchestrator**: Ready to process data.

**Run the pipeline (required once)**
To trigger the data fetch, training, and BigQuery upload, use the Swagger UI (`/docs`) `http://localhost:18000/docs` and execute the `/run`.

So, when you send data to `/ml/predict`, you provide the watch's details, and the API returns the estimated market price in the local currency.

## Power BI Integration
After running the pipeline, connect Power BI to these endpoints:

- **Cleaned Data**: `GET http://localhost:18000/prices/cleaned`

- **FX Rates**: `GET http://localhost:18000/fx`

- **ML Metrics**: `GET http://localhost:18000/ml/metrics`

- **Total Euros**: `GET http://localhost:18000/total/euros`

## Repo Structure
```bash
.
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── .env.example         # Template for .env (copy it, then fill in)
├── .env                 # Local environment variables (gitignored)
├── secrets/             # bq-sa.json (gitignored)
├── models/              # Saved model files
└── src/
    ├── main.py          # FastAPI & Orchestration
    ├── api_app.py       # API End Point Definitions
    ├── api_state.py     # Storing Variables in a Class
    ├── bq/              # BigQuery logic (Client, Query, Upload)
    ├── fx/              # Exchange rate logic
    └── ml/              # Preprocessing & Training

```
## Security Note
The `.env` file and the `secrets/` folder are intentionally excluded from version control via `.gitignore` to follow cloud security best practices. **Never commit your Service Account JSON key**.

## Performance Note
This application returns data in JSON format. Requesting too many rows (e.g., 20,000+) can crash your web browser because it cannot display that much text at once.

**Tip:** When testing on `localhost:8000`, keep the `limit` around **1,000 - 2,000** rows to prevent the webpage from becoming unresponsive.