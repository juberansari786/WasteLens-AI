# WasteLens AI

**WasteLens AI — Turning Food Waste into Actionable Intelligence.**

WasteLens AI is a Flask dashboard for restaurant teams to track inventory, recipes, orders, and food waste. Its local analytics turn operational records into cost, efficiency, expiry-risk, and waste-reduction insights.

## Features

- Track ingredient purchases, current stock, expiry status, and physical stock audits.
- Create menu items with ingredient recipes, recipe costs, margins, and cookable capacity.
- Record served orders and deduct recipe quantities from inventory.
- Log plate leftovers, kitchen over-preparation, and expired stock.
- Review local analytics, actionable kitchen insights, and archived daily reports.
- Load a 14-day presentation dataset or reset operational data for a fresh walkthrough.

Analytics are computed locally from the app's SQLite data; no external AI service or API key is required.

## Technology

- Python 3.10+
- Flask
- SQLite
- HTML, CSS, and JavaScript
- Vercel Python Functions

## Project structure

```text
WasteLens AI/
├── ai_engine.py          # Local analytics and recommendations
├── app.py                # Flask app and JSON endpoints
├── database.py           # SQLite schema, path, and transaction helpers
├── foodwaste.db          # Bundled demonstration database
├── requirements.txt      # Python dependencies
├── seed.py               # Initial and 14-day demonstration data
├── vercel.json           # Vercel build, routes, and included assets
├── Image/                # Project logo and image assets
├── static/
│   ├── css/style.css
│   ├── images/
│   ├── img/
│   └── js/app.js
└── templates/index.html
```

The bundled `foodwaste.db` contains demonstration restaurant records, not production customer data. It is included so the deployed app has a ready-to-view starting dataset.

## Run locally

From the project directory, create and activate a virtual environment, then install the dependencies:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>. On first start, the app initializes the SQLite schema and seeds a small example dataset if the database is empty. The default local database is `foodwaste.db` in the project directory. To use a separate database file, set `WASTELENS_DB_PATH` before starting the app.

To load the full presentation dataset, choose **Load 14-day demo** in the sidebar. This replaces operational records with 14 historical daily reports and a populated current day. **Reset blank** clears operational records while retaining the database schema and current operational date.

## Deploy to Vercel

1. Push this repository to GitHub.
2. In the Vercel dashboard, import the `juberansari786/WasteLens-AI` repository and deploy it. The included `vercel.json` selects Vercel's Python runtime, routes requests to `app.py`, and includes the templates, static assets, and demonstration database.
3. No environment variables are required for the default deployment.

Vercel's deployed application files are read-only. When `VERCEL` is set, `database.py` copies the bundled database to `/tmp/foodwaste.db` before opening it, so requests can write without changing the deployed file. Local runs continue to use the project database unless `WASTELENS_DB_PATH` is set.

**Important storage limitation:** Vercel's `/tmp` storage is temporary and instance-local. Changes to inventory, orders, and reports are not durable across instance restarts or deployments, and separate function instances may have separate database copies. This SQLite setup is intended for demos and evaluation, not persistent multi-instance production use. Use a persistent database only when the project is ready for that change.

## Future improvements

- Add a persistent database for deployments that need durable, shared data.
- Add authentication and role-based access for restaurant teams.
- Add automated regression tests and deployment checks.
