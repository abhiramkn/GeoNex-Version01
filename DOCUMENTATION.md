# CC0506 — Basic Location Validation, Distance Calculation & Map Visualization

## 1. Project Overview

Raw location datasets frequently contain out-of-range coordinates, malformed text strings, blank fields, or duplicate identifiers that break mapping libraries and distance computations. **CC0506 (GeoValidate)** is a lightweight, beginner-friendly geospatial workflow built with **Python Flask**, **HTML/CSS/JavaScript (inline)**, **Leaflet.js (+ offline Canvas fallback)**, and **AWS (DynamoDB, SNS, IAM, EC2, optional S3)**.

### Key Objectives
1. Define a standardized location record schema (`location_id`, `name`, `latitude`, `longitude`, `category`, `notes`).
2. Strictly validate coordinate bounds (`-90 <= latitude <= 90`, `-180 <= longitude <= 180`), reject non-numeric/blank/NaN/Infinity values, detect duplicate IDs, and flag edge cases such as Null Island `(0, 0)`.
3. Compute accurate **great-circle distances** using the **Haversine formula** in both **reference-point** (`1 → all`) and **pairwise** (`all unique pairs` + `N×N matrix`) modes, along with initial bearing, compass direction, and midpoint coordinates.
4. Store validated records, computed distances, and validation run audit logs in **Amazon DynamoDB** via **Boto3** (with automatic local fallback mode so the web app works immediately without cloud setup).
5. Publish alerts via **Amazon SNS** whenever malformed coordinates are flagged or a computed route exceeds a distance threshold.
6. Visualize clean locations, routes, and radius rings interactively using open-source **Leaflet.js** (plus a built-in offline Canvas world-projection fallback).
7. Support **Amazon EC2** deployment using **AWS IAM** Roles (zero hardcoded keys).

---

## 2. Folder Structure

Strictly follows the project convention — all HTML templates live inside `templates/` with inline CSS and JavaScript, all Python backend code lives inside `app.py`, and **no `static/` folder is used**.

```text
.
├── app.py                   # Complete Flask backend, validation, Haversine & AWS Boto3 integration
├── templates/
│   ├── base.html            # Shared responsive layout shell, sidebar navigation, inline CSS & JS utilities
│   ├── index.html           # Executive Dashboard with KPI cards, mini-map preview & audit tables
│   ├── validate.html        # Single-entry form, CSV/JSON upload, paste validator & flagged entries table
│   ├── distances.html       # Haversine calculator (reference/pairwise), unit toggle & heatmap matrix
│   ├── map.html             # Interactive Leaflet.js map + offline Canvas fallback & HTML map exporter
│   ├── records.html         # DynamoDB Table Explorer (Locations, Distances, Runs, SNS Log)
│   ├── aws.html             # Live Boto3 diagnostics, IAM Policy JSON, table schemas & EC2 commands
│   └── login.html           # GEONEX sign-in & account creation page with globe logo
├── geonex_logo.jpg          # GEONEX brand logo served at /logo.jpg (no static/ folder)
├── requirements.txt         # Python dependencies (Flask, boto3, python-dotenv, gunicorn)
├── .env.example             # Environment variable template (no real credentials)
├── sample_locations.csv     # Mixed valid + intentionally malformed CSV test dataset
├── sample_locations.json    # Mixed valid + intentionally malformed JSON test dataset
└── DOCUMENTATION.md         # Complete project & AWS deployment documentation
```

---

## 3. System Architecture

```mermaid
flowchart LR
    U[User / Browser] -->|HTTP :5000| F[Flask App - app.py on EC2]
    F --> V[Coordinate Validator]
    V -->|Invalid / Threshold Alerts| SNS[Amazon SNS Topic]
    V -->|Clean Records| H[Haversine Distance Engine]
    V -->|Clean Records| DDB1[(DynamoDB: CC0506_Locations)]
    H -->|Computed Routes| DDB2[(DynamoDB: CC0506_Distances)]
    V -->|Batch Audit Summary| DDB3[(DynamoDB: CC0506_ValidationRuns)]
    F -->|Optional Snapshot| S3[(Amazon S3 Bucket)]
    IAM[AWS IAM Role / Policy] -.->|Least-Privilege Auth| F
    F -->|GeoJSON / JSON| M[Leaflet.js + Offline Canvas Map]
```

> **Automatic Local Mode:** When `USE_AWS=false` (the default), `app.py` stores records in an in-memory repository pre-seeded with the mixed test dataset so beginners can test every page immediately. Flipping `USE_AWS=true` with valid AWS credentials/IAM Role switches seamlessly to live Amazon DynamoDB and Amazon SNS.

---

## 4. Location Record Schema & Validation Rules

| Field | Type | Required | Rules |
| :--- | :--- | :--- | :--- |
| `location_id` | String | Yes | Non-empty unique ID (DynamoDB Partition Key for `CC0506_Locations`) |
| `name` | String | Yes | Non-empty human-readable name |
| `latitude` | Number | Yes | Finite decimal number in `[-90, 90]`; rejects strings like `"28.6N"`, `"NaN"`, `"Inf"`, or blank values |
| `longitude` | Number | Yes | Finite decimal number in `[-180, 180]`; rejects strings like `"77.2E"`, `"NaN"`, `"Inf"`, or blank values |
| `category` | String | No | Defaults to `"General"` (e.g., `Landmark`, `Transit`, `Sensor`) |
| `notes` | String | No | Optional metadata |

### Additional Quality Checks
- **Duplicate ID detection:** Rejects repeated `location_id` values within the same batch or existing dataset.
- **Warning flags (non-fatal):**
  - Null Island `(0, 0)` warning to verify it is not a defaulted missing coordinate.
  - Polar boundary (`|latitude| = 90°`) and antimeridian boundary (`|longitude| = 180°`) notices.

---

## 5. Mathematical Reference (Haversine Formula)

Using mean Earth radius $R = 6371.0088\text{ km}$:

$$\Delta\phi = \phi_2 - \phi_1, \quad \Delta\lambda = \lambda_2 - \lambda_1$$

$$a = \sin^2\!\left(\frac{\Delta\phi}{2}\right) + \cos(\phi_1)\cos(\phi_2)\sin^2\!\left(\frac{\Delta\lambda}{2}\right)$$

$$c = 2 \cdot \operatorname{atan2}\!\left(\sqrt{a},\ \sqrt{1 - a}\right), \quad d = R \cdot c$$

- **Unit conversions:** `miles = km × 0.621371192`, `nautical miles = km × 0.539956803`
- **Initial bearing:** $\theta = (\operatorname{atan2}(\sin\Delta\lambda\cos\phi_2,\ \cos\phi_1\sin\phi_2 - \sin\phi_1\cos\phi_2\cos\Delta\lambda) + 360^\circ) \bmod 360^\circ$
- **Midpoint:** Great-circle spherical interpolation returning `(midpoint_lat, midpoint_lng)`

---

## 6. DynamoDB Database Design

Each project component has its own dedicated table with simple String partition keys for easy setup in the AWS Console.

| Table Name | Partition Key (Type) | Sort Key | Capacity Mode | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `CC0506_Locations` | `location_id` (`S`) | None | On-demand | Validated clean location records |
| `CC0506_Distances` | `distance_id` (`S`) | None | On-demand | Computed Haversine distances (`FROM__TO`), bearing & midpoint |
| `CC0506_ValidationRuns` | `run_id` (`S`) | None | On-demand | Batch validation summaries & SNS alert IDs |
| `CC0506_Users` | `email` (`S`) | None | On-demand | Registered GEONEX accounts (hashed passwords) |

### Sample Items

**`CC0506_Locations`**
```json
{
  "location_id": "LOC-001",
  "name": "India Gate, New Delhi",
  "latitude": 28.6129,
  "longitude": 77.2295,
  "category": "Landmark",
  "notes": "Reference hub in northern India",
  "status": "VALID",
  "is_valid": true,
  "warnings": [],
  "validated_at": "2026-12-22T04:15:00Z"
}
```

**`CC0506_Distances`**
```json
{
  "distance_id": "LOC-001__LOC-002",
  "from_id": "LOC-001",
  "from_name": "India Gate, New Delhi",
  "to_id": "LOC-002",
  "to_name": "Gateway of India, Mumbai",
  "distance_km": 1164.39,
  "distance_miles": 723.52,
  "distance_nm": 628.72,
  "bearing_deg": 203.2,
  "compass_direction": "SSW",
  "midpoint_lat": 23.79,
  "midpoint_lng": 74.94,
  "formula": "Haversine",
  "exceeds_threshold": false,
  "computed_at": "2026-12-22T04:15:00Z"
}
```

### Step-by-Step: Create Tables Manually in AWS Console
1. Sign in to the **AWS Management Console** and choose your region (default in this app: `ap-south-1`, Mumbai).
2. Navigate to **Services → DynamoDB → Tables → Create table**.
3. Create **Table 1**:
   - Table name: `CC0506_Locations`
   - Partition key: `location_id` (select **String**)
   - Table settings: choose **Customize settings** → **Capacity mode: On-demand**
   - Click **Create table**.
4. Repeat step 3 for **Table 2**:
   - Table name: `CC0506_Distances`
   - Partition key: `distance_id` (**String**)
   - Capacity mode: **On-demand**
5. Repeat step 3 for **Table 3**:
   - Table name: `CC0506_ValidationRuns`
   - Partition key: `run_id` (**String**)
   - Capacity mode: **On-demand**
6. Wait until all 3 tables show status **Active**.

> **Note:** Boto3 requires Python `Decimal` instead of `float` for DynamoDB writes. `app.py` automatically handles this via `to_dynamodb_safe()` and `from_dynamodb_safe()`.

---

## 7. Amazon SNS Setup (Alerts)

1. Go to **AWS Console → Simple Notification Service (SNS) → Topics → Create topic**.
2. Choose **Standard**, name it `CC0506-Alerts`, and click **Create topic**.
3. Copy the **Topic ARN** (e.g., `arn:aws:sns:ap-south-1:123456789012:CC0506-Alerts`).
4. Inside the topic, click **Create subscription**:
   - Protocol: **Email**
   - Endpoint: your email address
5. Open your inbox and click **Confirm subscription**.
6. Set `SNS_TOPIC_ARN=<your-topic-arn>` and `USE_AWS=true` in `.env` (or EC2 environment variables).

---

## 8. AWS IAM Setup (Least-Privilege Policy)

Never hardcode `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` inside `app.py`. Attach the policy below to an **EC2 IAM Role** (recommended) or use `aws configure` locally.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "CC0506DynamoDBAccess",
      "Effect": "Allow",
      "Action": [
        "dynamodb:DescribeTable",
        "dynamodb:PutItem",
        "dynamodb:GetItem",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem",
        "dynamodb:Scan",
        "dynamodb:Query",
        "dynamodb:BatchWriteItem"
      ],
      "Resource": [
        "arn:aws:dynamodb:ap-south-1:<ACCOUNT_ID>:table/CC0506_Locations",
        "arn:aws:dynamodb:ap-south-1:<ACCOUNT_ID>:table/CC0506_Distances",
        "arn:aws:dynamodb:ap-south-1:<ACCOUNT_ID>:table/CC0506_ValidationRuns",
        "arn:aws:dynamodb:ap-south-1:<ACCOUNT_ID>:table/CC0506_Users"
      ]
    },
    {
      "Sid": "CC0506SNSPublish",
      "Effect": "Allow",
      "Action": ["sns:Publish", "sns:GetTopicAttributes"],
      "Resource": "arn:aws:sns:ap-south-1:<ACCOUNT_ID>:CC0506-Alerts"
    },
    {
      "Sid": "CC0506OptionalS3Backup",
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject", "s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::cc0506-geospatial-backups-<ACCOUNT_ID>",
        "arn:aws:s3:::cc0506-geospatial-backups-<ACCOUNT_ID>/*"
      ]
    }
  ]
}
```

---

## 9. Optional AWS Lambda Reference Handler

If you also want to ingest coordinates serverless-style through **AWS Lambda + API Gateway** before reading them in Flask, create a Python 3.11+ Lambda function with the IAM role above and paste this handler:

```python
import json, math, os
from decimal import Decimal
import boto3

dynamodb = boto3.resource("dynamodb")
loc_table = dynamodb.Table(os.environ.get("DYNAMODB_LOCATIONS_TABLE", "CC0506_Locations"))
dist_table = dynamodb.Table(os.environ.get("DYNAMODB_DISTANCES_TABLE", "CC0506_Distances"))

def haversine_km(lat1, lng1, lat2, lng2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a))), 2)

def lambda_handler(event, context):
    body = json.loads(event["body"]) if isinstance(event.get("body"), str) else event
    records = body.get("records", [])
    valid, invalid = [], []
    for item in records:
        try:
            lat, lng = float(item["latitude"]), float(item["longitude"])
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ValueError("Out of bounds")
            clean = {
                "location_id": str(item["location_id"]),
                "name": str(item["name"]),
                "latitude": Decimal(str(round(lat, 6))),
                "longitude": Decimal(str(round(lng, 6))),
                "status": "VALID",
            }
            loc_table.put_item(Item=clean)
            valid.append(clean["location_id"])
        except Exception as exc:
            invalid.append({"id": item.get("location_id"), "reason": str(exc)})
    return {
        "statusCode": 200,
        "body": json.dumps({"saved": valid, "flagged": invalid}),
    }
```

---

## 10. Amazon EC2 Deployment Guide

1. Launch an **Amazon Linux 2023** (or Ubuntu 22.04) `t2.micro` / `t3.micro` EC2 instance.
2. In **Advanced details → IAM instance profile**, attach the IAM Role created in Section 8.
3. Configure the **Security Group** inbound rules:
   - SSH (`TCP 22`) — your IP only
   - Custom TCP (`TCP 5000`) — `0.0.0.0/0` (or behind Nginx on port 80/443)
4. SSH into the instance and run:

```bash
sudo yum update -y
sudo yum install -y python3 python3-pip git
cd ~
# Upload or git clone this project folder, then:
pip3 install -r requirements.txt

export USE_AWS=true
export AWS_REGION=ap-south-1
export DYNAMODB_LOCATIONS_TABLE=CC0506_Locations
export DYNAMODB_DISTANCES_TABLE=CC0506_Distances
export DYNAMODB_RUNS_TABLE=CC0506_ValidationRuns
export SNS_TOPIC_ARN=arn:aws:sns:ap-south-1:<ACCOUNT_ID>:CC0506-Alerts

# Start production server
gunicorn -w 2 -b 0.0.0.0:5000 app:app
```

5. Open `http://<EC2_PUBLIC_IP>:5000` in your browser and check `/api/health`.

---

## 11. Local Quickstart

```bash
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` in your browser. Click **Load Sample Dataset** anytime to reset and test the mixed dataset (12 valid + 6 malformed entries).

---

## 12. REST API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | EC2 / load balancer health check |
| `GET` | `/api/status` | Storage mode, AWS config & record counts |
| `GET` | `/api/dashboard` | Aggregated KPIs, routes, flagged entries & runs |
| `GET` | `/api/locations` | List valid locations and flagged invalid entries |
| `POST` | `/api/locations` | Validate & save a single location (400 if invalid + SNS alert) |
| `PUT` | `/api/locations/<id>` | Update and re-validate a location record |
| `DELETE` | `/api/locations/<id>` | Delete a location record |
| `POST` | `/api/validate` | Batch-validate JSON array or raw CSV text |
| `POST` | `/api/upload` | Upload `.csv` or `.json` dataset |
| `POST` | `/api/sample/load` | Reload built-in mixed dataset (valid + malformed) |
| `POST` | `/api/data/clear` | Clear local workspace data |
| `GET` | `/api/distances` | List stored distances & pairwise matrix |
| `POST` | `/api/distances/compute` | Compute reference-point or pairwise Haversine distances |
| `DELETE` | `/api/distances/<id>` | Delete a computed distance record |
| `GET` | `/api/runs` | Validation batch run history & SNS alert log |
| `GET` | `/api/export/geojson` | Download GeoJSON FeatureCollection (points + lines) |
| `GET` | `/api/export/csv?type=locations\|distances` | Download clean CSV export |
| `POST` | `/api/aws/test-dynamodb` | Describe and verify all 3 DynamoDB tables |
| `POST` | `/api/aws/test-sns` | Send a test SNS notification |
| `POST` | `/api/aws/backup-s3` | Upload JSON snapshot to optional S3 bucket |
| `GET` | `/api/aws/config-info` | Return non-secret AWS config, schemas & IAM policy JSON |

---

## 13. Testing Scenarios

The built-in dataset (`sample_locations.csv`) tests all key edge cases:
- **Valid iconic coordinates** (India Gate, Gateway of India, Bengaluru, Kolkata, Hyderabad, Chennai, London, New York, Tokyo, Sydney).
- **Exact boundary values:** `North Pole Station (90.0, 0.0)` passes validation with a polar notice.
- **Null Island warning:** `(0.0, 0.0)` passes validation with a data-quality warning.
- **Out-of-range latitude:** `124.75` and `-95.12` are rejected and flagged.
- **Out-of-range longitude:** `-215.40` and `181.50` are rejected and flagged.
- **Non-numeric coordinates:** `"28.61N"` and `"invalid_lng"` are rejected and flagged.
- **Missing/blank longitude:** `""` is rejected and flagged.
- **Duplicate `location_id`:** Second `LOC-001` is rejected and flagged.
- **Haversine accuracy reference:** London `(51.5007, -0.1246)` → New York `(40.7580, -73.9855)` ≈ **5,570 km**.

---

## 14. Beginner Troubleshooting

- **`Unable to locate credentials`:** Make sure `USE_AWS=false` for local testing, or attach an IAM Role on EC2 / run `aws configure` locally.
- **`ResourceNotFoundException` from DynamoDB:** Confirm all 3 tables exist in the exact `AWS_REGION` configured (`ap-south-1` by default).
- **Map tiles don't load offline:** The `/map` page automatically switches to the built-in offline Canvas world projection (supports zoom, pan, markers, distance lines, and popups) whenever the Leaflet CDN is unreachable.
