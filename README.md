# 🌍 GeoNex
### Location Intelligence & Distance Mapping System

GeoNex is a web-based geospatial application for validating location data, calculating geographical distances, and exploring locations through an interactive map. It helps identify inaccurate or duplicate coordinate records before they are used in mapping and distance analysis.

<p align="center">
  <img src="geonex_logo.jpg" alt="GeoNex logo" width="180">
</p>

<p align="center">
  <b>Validate coordinates · Calculate distances · Visualize locations</b>
</p>

---

## ✨ Features

- **Coordinate validation** — checks latitude and longitude values against valid geographical boundaries and rejects blank, non-numeric, and out-of-range values.
- **Duplicate detection** — identifies repeated location IDs in submitted datasets.
- **CSV and JSON support** — import location records and validate them in batches.
- **Distance calculator** — calculates great-circle distances using the Haversine formula, with reference-point and pairwise calculation modes.
- **Interactive map** — explore validated locations using Leaflet.js, with an offline Canvas fallback.
- **Data management** — view location records, distance results, and validation run information.
- **AWS integration** — optional Amazon DynamoDB storage and Amazon SNS alerts through Boto3; optional S3 backup configuration.
- **Local fallback** — run and explore the application without configuring AWS first.

## 🖥️ Screenshots

Screenshots make it easier to understand the application at a glance. Add your own screenshots in a folder named `screenshots/` and display them here.

Suggested screenshots:
1. Dashboard — `screenshots/dashboard.png`
2. Location validation — `screenshots/validation.png`
3. Interactive map — `screenshots/map.png`
4. Distance calculator — `screenshots/distance-calculator.png`
5. Data records or AWS status — `screenshots/records.png`

<!-- After adding the image files, uncomment and update the examples below:
<p align="center">
  <img src="screenshots/dashboard.png" alt="GeoNex dashboard" width="800">
</p>
<p align="center">
  <img src="screenshots/validation.png" alt="GeoNex location validation" width="800">
</p>
<p align="center">
  <img src="screenshots/map.png" alt="GeoNex interactive map" width="800">
</p>
-->

## 🧰 Technology Stack

| Area | Technologies |
| --- | --- |
| Backend | Python, Flask |
| Frontend | HTML, CSS, JavaScript |
| Mapping | Leaflet.js, Canvas fallback |
| Data formats | CSV, JSON |
| AWS integration | Boto3, Amazon DynamoDB, Amazon SNS |
| Optional cloud services | Amazon S3, Amazon EC2, AWS IAM |

## 🗂️ Project Structure

```text
GeoNex-Version01/
├── app.py                  # Flask application and backend logic
├── templates/              # HTML pages with inline CSS and JavaScript
├── geonex_logo.jpg         # GeoNex logo
├── login_bg.jpg            # Login page background
├── sample_locations.csv    # Sample CSV dataset
├── sample_locations.json   # Sample JSON dataset
├── demo_locations.csv      # Demo location data
├── requirements.txt        # Python dependencies
├── .env.example            # Example environment configuration
└── DOCUMENTATION.md        # Detailed project and AWS documentation
```

## 🚀 Run Locally

### 1. Clone the repository

```bash
git clone https://github.com/abhiramkn/GeoNex-Version01.git
cd GeoNex-Version01
```

### 2. Create and activate a virtual environment

**Windows**
```bash
python -m venv venv
venv\Scripts\activate
```

**macOS / Linux**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Copy `.env.example` to a new file named `.env` and review the settings. The application uses local fallback mode by default, so AWS configuration is not required for a basic local run.

### 5. Start the application

```bash
python app.py
```

Open **http://127.0.0.1:5000/** in your browser.

## ☁️ AWS Configuration

GeoNex includes optional AWS integration through Boto3:

- **Amazon DynamoDB** — stores validated locations, calculated distances, validation runs, and user records when AWS mode is configured.
- **Amazon SNS** — publishes configured validation and distance-threshold alerts.
- **AWS IAM** — supports permission-based access; an IAM role is recommended for cloud deployment.
- **Amazon S3** — optional dataset or report backup configuration.
- **Amazon EC2** — deployment-ready configuration is documented in the project guide.

To enable AWS mode, configure the required environment variables and AWS permissions, then set `USE_AWS=true`. See [DOCUMENTATION.md](DOCUMENTATION.md) for table setup, IAM permissions, SNS configuration, and deployment notes. Do not commit real credentials or secret keys.

## 📐 Distance Calculation

GeoNex uses the **Haversine formula** to calculate great-circle distance between two latitude/longitude points, accounting for the Earth's curvature. Results can be viewed in supported distance units.

## 🧪 Sample Data

Use the included sample datasets to explore validation:

- `sample_locations.csv`
- `sample_locations.json`
- `demo_locations.csv`

The sample data includes valid entries and intentionally malformed records for testing validation behaviour.

## 📚 Documentation

For detailed information about the data schema, validation rules, Haversine calculation, AWS setup, and deployment configuration, see **[DOCUMENTATION.md](DOCUMENTATION.md)**.

## 👥 Project Team

Developed as a collaborative **four-member team project**.

## 📄 License

No license has been specified for this repository yet. Please add a license file if you intend to define how others may use, modify, or distribute this project.
