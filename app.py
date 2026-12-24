"""
CC0506 — Basic Location Validation, Distance Calculation & Map Visualization
==============================================================================
Complete Python Flask backend with:
  1. Location record schema & coordinate validation (-90..90, -180..180)
  2. Haversine distance calculation (reference-point & pairwise + bearing/midpoint)
  3. AWS Boto3 integration:
       - Amazon DynamoDB (3 dedicated tables)
       - Amazon SNS (validation alerts & distance threshold notifications)
       - AWS IAM (least-privilege credential chain; zero hardcoded keys)
       - Amazon S3 (optional dataset/report backup)
       - Amazon EC2 (deployment ready: 0.0.0.0 host, /api/health endpoint)
  4. Smart local fallback mode so the website works immediately without AWS setup.

Run locally:
    pip install -r requirements.txt
    python app.py
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from flask import Flask, Response, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

# Optional .env support (safe fallback if python-dotenv is not installed)
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# Optional Boto3 support (safe fallback if boto3 is not installed yet)
try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

    BOTO3_AVAILABLE = True
except ImportError:
    boto3 = None
    BotoCoreError = Exception
    ClientError = Exception
    NoCredentialsError = Exception
    BOTO3_AVAILABLE = False

# ==============================================================================
# APPLICATION CONFIGURATION
# ==============================================================================

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "geonex-cc0506-local-dev-secret-change-in-production")
app.config["JSON_SORT_KEYS"] = False
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB max upload
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

AWS_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "ap-south-1"))
USE_AWS = os.getenv("USE_AWS", "false").strip().lower() in {"1", "true", "yes", "on"}

# Dedicated CC0506 DynamoDB table names
DYNAMODB_LOCATIONS_TABLE = os.getenv("DYNAMODB_LOCATIONS_TABLE", "CC0506_Locations")
DYNAMODB_DISTANCES_TABLE = os.getenv("DYNAMODB_DISTANCES_TABLE", "CC0506_Distances")
DYNAMODB_RUNS_TABLE = os.getenv("DYNAMODB_RUNS_TABLE", "CC0506_ValidationRuns")
DYNAMODB_USERS_TABLE = os.getenv("DYNAMODB_USERS_TABLE", "CC0506_Users")

# Demo login account (seeded automatically for local/first-time testing)
DEMO_USER_EMAIL = os.getenv("DEMO_USER_EMAIL", "admin@geonex.app").strip().lower()
DEMO_USER_PASSWORD = os.getenv("DEMO_USER_PASSWORD", "Password123!")
DEMO_USER_NAME = os.getenv("DEMO_USER_NAME", "GeoNex Admin")

LOGO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "geonex_logo.jpg")
LOGIN_BG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "login_bg.jpg")

# Amazon SNS & optional Amazon S3 configuration
SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "").strip()
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "").strip()
DEFAULT_ALERT_THRESHOLD_KM = float(os.getenv("DISTANCE_ALERT_THRESHOLD_KM", "5000"))

EARTH_RADIUS_KM = 6371.0088
KM_TO_MILES = 0.621371192
KM_TO_NM = 0.539956803


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ==============================================================================
# SAMPLE DATASET (Valid Iconic Locations + Intentionally Malformed Entries)
# ==============================================================================

SAMPLE_MIXED_DATASET: list[dict[str, Any]] = [
    # Valid global & Indian geospatial points
    {"location_id": "LOC-001", "name": "India Gate, New Delhi", "latitude": 28.6129, "longitude": 77.2295, "category": "Landmark", "notes": "Reference hub in northern India"},
    {"location_id": "LOC-002", "name": "Gateway of India, Mumbai", "latitude": 18.9220, "longitude": 72.8347, "category": "Landmark", "notes": "Western coastal port monument"},
    {"location_id": "LOC-003", "name": "Vidhana Soudha, Bengaluru", "latitude": 12.9796, "longitude": 77.5907, "category": "Civic", "notes": "Southern tech corridor node"},
    {"location_id": "LOC-004", "name": "Howrah Bridge, Kolkata", "latitude": 22.5851, "longitude": 88.3468, "category": "Transit", "notes": "Eastern river crossing"},
    {"location_id": "LOC-005", "name": "Charminar, Hyderabad", "latitude": 17.3616, "longitude": 78.4747, "category": "Landmark", "notes": "Deccan plateau anchor"},
    {"location_id": "LOC-006", "name": "Marina Beach, Chennai", "latitude": 13.0500, "longitude": 80.2824, "category": "Coastal", "notes": "Coromandel coast station"},
    {"location_id": "LOC-007", "name": "Big Ben, London", "latitude": 51.5007, "longitude": -0.1246, "category": "Global Hub", "notes": "Prime meridian reference nearby"},
    {"location_id": "LOC-008", "name": "Times Square, New York", "latitude": 40.7580, "longitude": -73.9855, "category": "Global Hub", "notes": "North America reference point"},
    {"location_id": "LOC-009", "name": "Tokyo Tower, Tokyo", "latitude": 35.6586, "longitude": 139.7454, "category": "Global Hub", "notes": "East Asia telemetry station"},
    {"location_id": "LOC-010", "name": "Sydney Opera House", "latitude": -33.8568, "longitude": 151.2153, "category": "Global Hub", "notes": "Southern hemisphere checkpoint"},
    # Edge-case valid point (Null Island warning)
    {"location_id": "LOC-011", "name": "Gulf of Guinea Buoy (0, 0)", "latitude": 0.0, "longitude": 0.0, "category": "Sensor", "notes": "Valid coordinate but triggers Null Island warning"},
    # Boundary valid point
    {"location_id": "LOC-012", "name": "North Pole Station", "latitude": 90.0, "longitude": 0.0, "category": "Boundary", "notes": "Exact upper latitude boundary"},
    # Intentionally malformed / invalid entries for pipeline testing
    {"location_id": "BAD-001", "name": "Out-of-Range Latitude", "latitude": 124.75, "longitude": 77.20, "category": "Test Error", "notes": "Latitude exceeds +90 limit"},
    {"location_id": "BAD-002", "name": "Out-of-Range Longitude", "latitude": 19.07, "longitude": -215.40, "category": "Test Error", "notes": "Longitude below -180 limit"},
    {"location_id": "BAD-003", "name": "Non-Numeric Coordinate", "latitude": "28.61N", "longitude": "invalid_lng", "category": "Test Error", "notes": "Contains letters instead of decimal degrees"},
    {"location_id": "BAD-004", "name": "Missing Longitude", "latitude": 12.97, "longitude": "", "category": "Test Error", "notes": "Blank longitude value"},
    {"location_id": "BAD-005", "name": "South Pole Overflow", "latitude": -95.12, "longitude": 181.50, "category": "Test Error", "notes": "Both latitude and longitude out of bounds"},
    {"location_id": "LOC-001", "name": "Duplicate ID Entry", "latitude": 28.6139, "longitude": 77.2090, "category": "Test Error", "notes": "Collides with existing LOC-001"},
]

# ==============================================================================
# DYNAMODB TYPE HELPERS
# ==============================================================================


def to_dynamodb_safe(value: Any) -> Any:
    """Recursively convert floats to Decimal for Boto3 DynamoDB compatibility."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return Decimal(str(round(value, 6)))
    if isinstance(value, list):
        return [to_dynamodb_safe(v) for v in value]
    if isinstance(value, dict):
        return {k: to_dynamodb_safe(v) for k, v in value.items() if v is not None}
    return value


def from_dynamodb_safe(value: Any) -> Any:
    """Recursively convert DynamoDB Decimal values back to JSON-friendly numbers."""
    if isinstance(value, Decimal):
        if value == int(value):
            return int(value)
        return float(value)
    if isinstance(value, list):
        return [from_dynamodb_safe(v) for v in value]
    if isinstance(value, dict):
        return {k: from_dynamodb_safe(v) for k, v in value.items()}
    return value


# ==============================================================================
# AWS SERVICE MANAGER (DynamoDB, SNS, Optional S3)
# ==============================================================================


class AWSManager:
    """
    Centralizes Boto3 clients using the standard AWS credential chain.
    Never hardcodes access keys: automatically uses EC2 IAM Role,
    environment variables, or ~/.aws/credentials when available.
    """

    def __init__(self) -> None:
        self.region = AWS_REGION
        self.use_aws = USE_AWS
        self.dynamodb_enabled = False
        self.dynamodb_error: str | None = None
        self.sns_error: str | None = None
        self.last_sns_check: str | None = None
        self.dynamodb = None
        self.sns = None
        self.s3 = None

        if self.use_aws and BOTO3_AVAILABLE:
            try:
                self.dynamodb = boto3.resource("dynamodb", region_name=self.region)
                self.sns = boto3.client("sns", region_name=self.region)
                self.s3 = boto3.client("s3", region_name=self.region)
                self.dynamodb_enabled = True
            except Exception as exc:
                self.dynamodb_error = str(exc)
                self.dynamodb_enabled = False

    def _get_table(self, table_name: str):
        if not self.dynamodb:
            self.dynamodb = boto3.resource("dynamodb", region_name=self.region)
        return self.dynamodb.Table(table_name)

    def test_dynamodb(self) -> dict[str, Any]:
        """Verify live connectivity to all three CC0506 DynamoDB tables."""
        if not BOTO3_AVAILABLE:
            return {
                "ok": False,
                "mode": "local",
                "message": "boto3 is not installed. Run: pip install boto3",
                "tables": {},
            }
        table_statuses: dict[str, Any] = {}
        all_ok = True
        for key, table_name in [
            ("locations", DYNAMODB_LOCATIONS_TABLE),
            ("distances", DYNAMODB_DISTANCES_TABLE),
            ("runs", DYNAMODB_RUNS_TABLE),
            ("users", DYNAMODB_USERS_TABLE),
        ]:
            try:
                client = boto3.client("dynamodb", region_name=self.region)
                desc = client.describe_table(TableName=table_name)["Table"]
                table_statuses[key] = {
                    "table_name": table_name,
                    "status": desc.get("TableStatus", "UNKNOWN"),
                    "item_count": desc.get("ItemCount", 0),
                    "key_schema": desc.get("KeySchema", []),
                    "ok": True,
                }
            except (NoCredentialsError, ClientError, BotoCoreError, Exception) as exc:
                all_ok = False
                table_statuses[key] = {
                    "table_name": table_name,
                    "status": "UNREACHABLE",
                    "error": str(exc),
                    "ok": False,
                }
        return {
            "ok": all_ok,
            "region": self.region,
            "use_aws": self.use_aws,
            "message": (
                "All CC0506 DynamoDB tables are active and reachable."
                if all_ok
                else "One or more DynamoDB tables could not be reached. Using local fallback mode."
            ),
            "tables": table_statuses,
        }

    def publish_sns_alert(self, subject: str, message: str, attributes: dict[str, str] | None = None) -> dict[str, Any]:
        """
        Publish an alert to Amazon SNS when configured.
        Falls back cleanly to a local simulated notification log otherwise.
        """
        timestamp = utc_now_iso()
        entry = {
            "alert_id": f"SNS-{uuid.uuid4().hex[:8].upper()}",
            "subject": subject[:100],
            "message": message,
            "timestamp": timestamp,
            "topic_arn": SNS_TOPIC_ARN or "Not configured (simulated locally)",
            "delivered": False,
            "mode": "simulated",
        }

        if not (BOTO3_AVAILABLE and SNS_TOPIC_ARN and self.use_aws):
            entry["note"] = (
                "Simulated locally. Set USE_AWS=true and SNS_TOPIC_ARN to send real Amazon SNS emails/SMS."
            )
            store.sns_logs.insert(0, entry)
            store.sns_logs = store.sns_logs[:50]
            return entry

        try:
            client = self.sns or boto3.client("sns", region_name=self.region)
            kwargs: dict[str, Any] = {
                "TopicArn": SNS_TOPIC_ARN,
                "Subject": subject[:100],
                "Message": message,
            }
            if attributes:
                kwargs["MessageAttributes"] = {
                    k: {"DataType": "String", "StringValue": str(v)}
                    for k, v in attributes.items()
                }
            resp = client.publish(**kwargs)
            entry["delivered"] = True
            entry["mode"] = "aws_sns"
            entry["message_id"] = resp.get("MessageId")
            entry["note"] = "Published to Amazon SNS successfully."
        except Exception as exc:
            self.sns_error = str(exc)
            entry["delivered"] = False
            entry["mode"] = "error_fallback"
            entry["error"] = str(exc)
            entry["note"] = "SNS publish failed; logged locally."

        store.sns_logs.insert(0, entry)
        store.sns_logs = store.sns_logs[:50]
        return entry

    def backup_to_s3(self, payload: dict[str, Any], prefix: str = "cc0506-backups") -> dict[str, Any]:
        """Optional Amazon S3 backup for clean JSON snapshots."""
        filename = f"{prefix}/snapshot-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.json"
        if not (BOTO3_AVAILABLE and S3_BUCKET_NAME and self.use_aws):
            return {
                "ok": False,
                "mode": "simulated",
                "key": filename,
                "message": "Set USE_AWS=true and S3_BUCKET_NAME in environment to upload backups to Amazon S3.",
            }
        try:
            client = self.s3 or boto3.client("s3", region_name=self.region)
            body = json.dumps(payload, indent=2).encode("utf-8")
            client.put_object(
                Bucket=S3_BUCKET_NAME,
                Key=filename,
                Body=body,
                ContentType="application/json",
            )
            return {
                "ok": True,
                "mode": "aws_s3",
                "bucket": S3_BUCKET_NAME,
                "key": filename,
                "size_bytes": len(body),
                "message": f"Uploaded backup to s3://{S3_BUCKET_NAME}/{filename}",
            }
        except Exception as exc:
            return {
                "ok": False,
                "mode": "error",
                "message": f"S3 upload failed: {exc}",
            }


# ==============================================================================
# IN-MEMORY / DYNAMODB UNIFIED DATA STORE
# ==============================================================================


class DataStore:
    """
    Unified repository supporting both Amazon DynamoDB (when USE_AWS=true)
    and fast local in-memory storage (for instant beginner-friendly testing).
    """

    def __init__(self) -> None:
        self.locations: dict[str, dict[str, Any]] = {}
        self.flagged_records: list[dict[str, Any]] = []
        self.distances: dict[str, dict[str, Any]] = {}
        self.runs: list[dict[str, Any]] = []
        self.sns_logs: list[dict[str, Any]] = []
        self.users: dict[str, dict[str, Any]] = {}

    def save_user(self, user: dict[str, Any]) -> tuple[bool, str]:
        email = user["email"].strip().lower()
        user["email"] = email
        self.users[email] = user
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_USERS_TABLE)
                table.put_item(Item=to_dynamodb_safe(user))
                return True, "dynamodb"
            except Exception as exc:
                aws.dynamodb_error = str(exc)
                return True, "local_fallback"
        return True, "local"

    def get_user(self, email: str) -> dict[str, Any] | None:
        key = email.strip().lower()
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_USERS_TABLE)
                resp = table.get_item(Key={"email": key})
                item = resp.get("Item")
                if item:
                    clean = from_dynamodb_safe(item)
                    self.users[key] = clean
                    return clean
            except Exception as exc:
                aws.dynamodb_error = str(exc)
        return self.users.get(key)

    def save_location(self, record: dict[str, Any]) -> tuple[bool, str]:
        loc_id = record["location_id"]
        self.locations[loc_id] = record

        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_LOCATIONS_TABLE)
                table.put_item(Item=to_dynamodb_safe(record))
                return True, "dynamodb"
            except Exception as exc:
                aws.dynamodb_error = str(exc)
                return True, "local_fallback"
        return True, "local"

    def list_locations(self) -> list[dict[str, Any]]:
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_LOCATIONS_TABLE)
                resp = table.scan()
                items = [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                while "LastEvaluatedKey" in resp:
                    resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
                    items.extend(from_dynamodb_safe(i) for i in resp.get("Items", []))
                items.sort(key=lambda x: x.get("location_id", ""))
                self.locations = {i["location_id"]: i for i in items if "location_id" in i}
                return items
            except Exception as exc:
                aws.dynamodb_error = str(exc)
        items = list(self.locations.values())
        items.sort(key=lambda x: x.get("location_id", ""))
        return items

    def delete_location(self, location_id: str) -> bool:
        existed = location_id in self.locations
        self.locations.pop(location_id, None)
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_LOCATIONS_TABLE)
                table.delete_item(Key={"location_id": location_id})
                return True
            except Exception as exc:
                aws.dynamodb_error = str(exc)
        return existed

    def save_distance(self, record: dict[str, Any]) -> tuple[bool, str]:
        dist_id = record["distance_id"]
        self.distances[dist_id] = record
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_DISTANCES_TABLE)
                table.put_item(Item=to_dynamodb_safe(record))
                return True, "dynamodb"
            except Exception as exc:
                aws.dynamodb_error = str(exc)
                return True, "local_fallback"
        return True, "local"

    def list_distances(self) -> list[dict[str, Any]]:
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_DISTANCES_TABLE)
                resp = table.scan()
                items = [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                while "LastEvaluatedKey" in resp:
                    resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
                    items.extend(from_dynamodb_safe(i) for i in resp.get("Items", []))
                items.sort(key=lambda x: x.get("computed_at", ""), reverse=True)
                self.distances = {i["distance_id"]: i for i in items if "distance_id" in i}
                return items
            except Exception as exc:
                aws.dynamodb_error = str(exc)
        items = list(self.distances.values())
        items.sort(key=lambda x: (x.get("computed_at", ""), x.get("distance_km", 0)), reverse=True)
        return items

    def delete_distance(self, distance_id: str) -> bool:
        existed = distance_id in self.distances
        self.distances.pop(distance_id, None)
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_DISTANCES_TABLE)
                table.delete_item(Key={"distance_id": distance_id})
                return True
            except Exception as exc:
                aws.dynamodb_error = str(exc)
        return existed

    def save_run(self, run: dict[str, Any]) -> tuple[bool, str]:
        self.runs.insert(0, run)
        self.runs = self.runs[:100]
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_RUNS_TABLE)
                table.put_item(Item=to_dynamodb_safe(run))
                return True, "dynamodb"
            except Exception as exc:
                aws.dynamodb_error = str(exc)
                return True, "local_fallback"
        return True, "local"

    def list_runs(self) -> list[dict[str, Any]]:
        if aws.use_aws and aws.dynamodb_enabled:
            try:
                table = aws._get_table(DYNAMODB_RUNS_TABLE)
                resp = table.scan()
                items = [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                items.sort(key=lambda x: x.get("executed_at", ""), reverse=True)
                self.runs = items
                return items
            except Exception as exc:
                aws.dynamodb_error = str(exc)
        return list(self.runs)

    def clear_local(self) -> None:
        self.locations.clear()
        self.flagged_records.clear()
        self.distances.clear()
        self.runs.clear()


aws = AWSManager()
store = DataStore()


# ==============================================================================
# COORDINATE VALIDATION ENGINE
# ==============================================================================


def _parse_strict_float(raw_value: Any) -> tuple[float | None, str | None]:
    """Parse a value strictly as a finite float; reject strings with letters/units."""
    if raw_value is None:
        return None, "missing"
    if isinstance(raw_value, bool):
        return None, "boolean is not a valid coordinate"
    if isinstance(raw_value, (int, float, Decimal)):
        val = float(raw_value)
    elif isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if cleaned == "" or cleaned.lower() in {"null", "none", "n/a", "na", "-"}:
            return None, "missing"
        # Reject trailing letters like "28.6N" or "77.2E"
        if not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", cleaned):
            return None, f"non-numeric value '{cleaned}'"
        try:
            val = float(cleaned)
        except (ValueError, InvalidOperation):
            return None, f"could not parse '{cleaned}'"
    else:
        return None, f"unsupported type ({type(raw_value).__name__})"

    if math.isnan(val) or math.isinf(val):
        return None, "value is NaN or Infinity"
    return val, None


def validate_location_record(
    raw: dict[str, Any],
    seen_ids: set[str] | None = None,
    row_index: int | None = None,
) -> dict[str, Any]:
    """
    Validate a single location record against the CC0506 schema:
      - location_id : required non-empty string, unique within batch
      - name        : required non-empty string
      - latitude    : required finite number in [-90, 90]
      - longitude   : required finite number in [-180, 180]
      - category    : optional string (defaults to "General")
      - notes       : optional string
    """
    errors: list[str] = []
    warnings: list[str] = []

    loc_id = str(raw.get("location_id") if raw.get("location_id") is not None else raw.get("id", "")).strip()
    name = str(raw.get("name", "")).strip() if raw.get("name") is not None else ""
    category = str(raw.get("category", "General")).strip() if raw.get("category") is not None else "General"
    notes = str(raw.get("notes", "")).strip() if raw.get("notes") is not None else ""

    raw_lat = raw.get("latitude") if "latitude" in raw else raw.get("lat")
    raw_lng = (
        raw.get("longitude")
        if "longitude" in raw
        else raw.get("lng", raw.get("lon"))
    )

    if not loc_id:
        errors.append("location_id is required and cannot be blank.")
    elif seen_ids is not None:
        if loc_id in seen_ids:
            errors.append(f"Duplicate location_id '{loc_id}' detected.")
        else:
            seen_ids.add(loc_id)

    if not name:
        errors.append("name is required and cannot be blank.")

    lat, lat_err = _parse_strict_float(raw_lat)
    if lat_err:
        errors.append(f"Invalid latitude: {lat_err}.")
    elif lat is not None and (lat < -90.0 or lat > 90.0):
        errors.append(f"Latitude {lat} is out of valid bounds [-90, 90].")

    lng, lng_err = _parse_strict_float(raw_lng)
    if lng_err:
        errors.append(f"Invalid longitude: {lng_err}.")
    elif lng is not None and (lng < -180.0 or lng > 180.0):
        errors.append(f"Longitude {lng} is out of valid bounds [-180, 180].")

    # Helpful geospatial data-quality warnings (do not fail validation)
    if not errors and lat == 0.0 and lng == 0.0:
        warnings.append("Null Island (0, 0): confirm this is not a defaulted missing coordinate.")
    if not errors and lat is not None and abs(lat) == 90.0:
        warnings.append("Polar boundary latitude (±90°): longitude converges at the pole.")
    if not errors and lng is not None and abs(lng) == 180.0:
        warnings.append("Antimeridian boundary longitude (±180°).")

    is_valid = len(errors) == 0

    result: dict[str, Any] = {
        "location_id": loc_id or f"INVALID-{row_index or uuid.uuid4().hex[:5].upper()}",
        "name": name or "(Unnamed)",
        "latitude": round(lat, 6) if (lat is not None and not lat_err) else raw_lat,
        "longitude": round(lng, 6) if (lng is not None and not lng_err) else raw_lng,
        "category": category or "General",
        "notes": notes,
        "is_valid": is_valid,
        "status": "VALID" if is_valid else "INVALID",
        "errors": errors,
        "warnings": warnings,
        "validated_at": utc_now_iso(),
    }
    if row_index is not None:
        result["row_index"] = row_index
    return result


def validate_batch(records: list[dict[str, Any]], source: str = "manual") -> dict[str, Any]:
    """Validate an entire batch of records and summarize valid/invalid/warning counts."""
    seen_ids: set[str] = set()
    valid_records: list[dict[str, Any]] = []
    invalid_records: list[dict[str, Any]] = []
    warning_count = 0

    for idx, raw in enumerate(records, start=1):
        if not isinstance(raw, dict):
            invalid_records.append(
                {
                    "row_index": idx,
                    "location_id": f"INVALID-{idx}",
                    "name": "(Malformed Row)",
                    "latitude": None,
                    "longitude": None,
                    "category": "Error",
                    "notes": "",
                    "is_valid": False,
                    "status": "INVALID",
                    "errors": ["Record must be a JSON object or CSV row dictionary."],
                    "warnings": [],
                    "validated_at": utc_now_iso(),
                }
            )
            continue
        validated = validate_location_record(raw, seen_ids=seen_ids, row_index=idx)
        if validated["warnings"]:
            warning_count += 1
        if validated["is_valid"]:
            valid_records.append(validated)
        else:
            invalid_records.append(validated)

    run_summary = {
        "run_id": f"RUN-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}",
        "source": source,
        "total_records": len(records),
        "valid_count": len(valid_records),
        "invalid_count": len(invalid_records),
        "warning_count": warning_count,
        "validation_rate": round((len(valid_records) / len(records)) * 100, 1) if records else 0.0,
        "executed_at": utc_now_iso(),
    }

    return {
        "run": run_summary,
        "valid_records": valid_records,
        "invalid_records": invalid_records,
        "all_records": valid_records + invalid_records,
    }


def parse_csv_text(text: str) -> list[dict[str, Any]]:
    """Parse CSV text into normalized record dicts."""
    reader = csv.DictReader(io.StringIO(text.strip()))
    records: list[dict[str, Any]] = []
    for row in reader:
        normalized = {str(k).strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k is not None}
        records.append(
            {
                "location_id": normalized.get("location_id") or normalized.get("id", ""),
                "name": normalized.get("name") or normalized.get("title") or normalized.get("label", ""),
                "latitude": normalized.get("latitude") if "latitude" in normalized else normalized.get("lat", ""),
                "longitude": (
                    normalized.get("longitude")
                    if "longitude" in normalized
                    else normalized.get("lng", normalized.get("lon", ""))
                ),
                "category": normalized.get("category", "General"),
                "notes": normalized.get("notes", ""),
            }
        )
    return records


# ==============================================================================
# HAVERSINE DISTANCE, BEARING & MIDPOINT ENGINE
# ==============================================================================


def haversine_metrics(lat1: float, lng1: float, lat2: float, lng2: float) -> dict[str, Any]:
    """
    Calculate great-circle distance, initial bearing, compass direction, and midpoint
    between two geographic coordinates using the Haversine formula.
    """
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    a = min(1.0, max(0.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    distance_km = EARTH_RADIUS_KM * c

    # Initial bearing (0° = North, 90° = East, 180° = South, 270° = West)
    y = math.sin(d_lambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lambda)
    bearing_deg = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0
    compass_dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    compass = compass_dirs[int((bearing_deg + 22.5) // 45) % 8]

    # Great-circle midpoint
    bx = math.cos(phi2) * math.cos(d_lambda)
    by = math.cos(phi2) * math.sin(d_lambda)
    mid_phi = math.atan2(
        math.sin(phi1) + math.sin(phi2),
        math.sqrt((math.cos(phi1) + bx) ** 2 + by ** 2),
    )
    mid_lambda = math.radians(lng1) + math.atan2(by, math.cos(phi1) + bx)
    mid_lat = math.degrees(mid_phi)
    mid_lng = ((math.degrees(mid_lambda) + 540.0) % 360.0) - 180.0

    return {
        "distance_km": round(distance_km, 2),
        "distance_miles": round(distance_km * KM_TO_MILES, 2),
        "distance_nm": round(distance_km * KM_TO_NM, 2),
        "bearing_deg": round(bearing_deg, 1),
        "compass_direction": compass,
        "midpoint_lat": round(mid_lat, 5),
        "midpoint_lng": round(mid_lng, 5),
    }


def compute_distance_records(
    locations: list[dict[str, Any]],
    mode: str = "reference",
    reference_id: str | None = None,
    threshold_km: float | None = None,
) -> dict[str, Any]:
    """Compute either reference-point distances or all unique pairwise distances."""
    valid_locs = [loc for loc in locations if loc.get("is_valid", True)]
    if len(valid_locs) < 2:
        return {
            "pairs": [],
            "matrix": {},
            "stats": {"count": 0, "min_km": 0, "max_km": 0, "avg_km": 0, "total_km": 0},
        }

    loc_map = {loc["location_id"]: loc for loc in valid_locs}
    pairs: list[dict[str, Any]] = []
    timestamp = utc_now_iso()

    def make_pair(a: dict[str, Any], b: dict[str, Any], calc_mode: str) -> dict[str, Any]:
        metrics = haversine_metrics(float(a["latitude"]), float(a["longitude"]), float(b["latitude"]), float(b["longitude"]))
        exceeds = threshold_km is not None and metrics["distance_km"] > threshold_km
        return {
            "distance_id": f"{a['location_id']}__{b['location_id']}",
            "from_id": a["location_id"],
            "from_name": a["name"],
            "from_lat": float(a["latitude"]),
            "from_lng": float(a["longitude"]),
            "to_id": b["location_id"],
            "to_name": b["name"],
            "to_lat": float(b["latitude"]),
            "to_lng": float(b["longitude"]),
            "mode": calc_mode,
            "formula": "Haversine",
            "exceeds_threshold": exceeds,
            "computed_at": timestamp,
            **metrics,
        }

    if mode == "reference":
        ref = loc_map.get(reference_id or "") or valid_locs[0]
        for other in valid_locs:
            if other["location_id"] == ref["location_id"]:
                continue
            pairs.append(make_pair(ref, other, "reference"))
        pairs.sort(key=lambda x: x["distance_km"])
    else:
        for i in range(len(valid_locs)):
            for j in range(i + 1, len(valid_locs)):
                pairs.append(make_pair(valid_locs[i], valid_locs[j], "pairwise"))
        pairs.sort(key=lambda x: x["distance_km"])

    # Full NxN matrix for heatmap / matrix view (limit display safely to 20 points)
    matrix_locs = valid_locs[:20]
    matrix = {
        "labels": [{"id": l["location_id"], "name": l["name"]} for l in matrix_locs],
        "values": [
            [
                0.0
                if i == j
                else haversine_metrics(
                    float(matrix_locs[i]["latitude"]),
                    float(matrix_locs[i]["longitude"]),
                    float(matrix_locs[j]["latitude"]),
                    float(matrix_locs[j]["longitude"]),
                )["distance_km"]
                for j in range(len(matrix_locs))
            ]
            for i in range(len(matrix_locs))
        ],
    }

    km_vals = [p["distance_km"] for p in pairs]
    stats = {
        "count": len(pairs),
        "min_km": min(km_vals) if km_vals else 0.0,
        "max_km": max(km_vals) if km_vals else 0.0,
        "avg_km": round(sum(km_vals) / len(km_vals), 2) if km_vals else 0.0,
        "total_km": round(sum(km_vals), 2) if km_vals else 0.0,
        "threshold_exceeded_count": sum(1 for p in pairs if p.get("exceeds_threshold")),
    }
    return {"pairs": pairs, "matrix": matrix, "stats": stats}


def seed_initial_demo_data() -> None:
    """Pre-load the mixed sample dataset once so the app is immediately rich and interactive."""
    if store.locations or store.runs:
        return
    result = validate_batch(SAMPLE_MIXED_DATASET, source="sample_seed")
    for rec in result["valid_records"]:
        store.save_location(rec)
    store.flagged_records = result["invalid_records"]

    # Compute initial reference distances from LOC-001 (India Gate, New Delhi)
    dist_data = compute_distance_records(result["valid_records"], mode="reference", reference_id="LOC-001", threshold_km=DEFAULT_ALERT_THRESHOLD_KM)
    for pair in dist_data["pairs"]:
        store.save_distance(pair)

    alert = aws.publish_sns_alert(
        subject="[CC0506] Initial Pipeline Validation Alert",
        message=(
            f"Sample dataset processed: {result['run']['valid_count']} valid records saved, "
            f"{result['run']['invalid_count']} malformed entries flagged for review."
        ),
        attributes={"source": "sample_seed", "invalid_count": str(result["run"]["invalid_count"])},
    )
    run = result["run"]
    run["sns_alert_id"] = alert["alert_id"]
    run["sns_mode"] = alert["mode"]
    store.save_run(run)


def seed_demo_user() -> None:
    """Seed one default demo account so sign-in works immediately."""
    if not store.users.get(DEMO_USER_EMAIL):
        store.users[DEMO_USER_EMAIL] = {
            "email": DEMO_USER_EMAIL,
            "name": DEMO_USER_NAME,
            "password_hash": generate_password_hash(DEMO_USER_PASSWORD),
            "role": "Admin",
            "created_at": utc_now_iso(),
        }


seed_demo_user()
seed_initial_demo_data()


# ==============================================================================
# AUTHENTICATION & LOGO ROUTES
# ==============================================================================

PUBLIC_PATHS = {
    "/login",
    "/logo.jpg",
    "/login-bg.jpg",
    "/api/health",
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/logout",
}


def get_current_user() -> dict[str, Any] | None:
    email = session.get("user_email")
    if not email:
        return None
    user = store.get_user(email)
    if user:
        return {
            "email": user["email"],
            "name": user.get("name", user["email"].split("@")[0]),
            "role": user.get("role", "Analyst"),
        }
    return {
        "email": email,
        "name": session.get("user_name", email.split("@")[0]),
        "role": session.get("user_role", "Analyst"),
    }


@app.context_processor
def inject_user():
    return {"current_user": get_current_user()}


@app.before_request
def require_login():
    if request.path in PUBLIC_PATHS:
        return None
    if not session.get("user_email"):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "message": "Authentication required. Please sign in."}), 401
        return redirect(url_for("page_login"))
    return None


@app.route("/logo.jpg")
def serve_logo():
    """Serve the GEONEX logo directly from the project root (no static/ folder)."""
    if os.path.exists(LOGO_PATH):
        return send_file(LOGO_PATH, mimetype="image/jpeg")
    return Response("Logo not found", status=404)


@app.route("/login-bg.jpg")
def serve_login_bg():
    """Serve the Earth sunrise background image directly from the project root."""
    if os.path.exists(LOGIN_BG_PATH):
        return send_file(LOGIN_BG_PATH, mimetype="image/jpeg")
    return Response("Background image not found", status=404)


@app.route("/login")
def page_login():
    if session.get("user_email"):
        return redirect(url_for("page_dashboard"))
    return render_template("login.html", demo_email=DEMO_USER_EMAIL, demo_password=DEMO_USER_PASSWORD)


@app.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))
    if not email or not password:
        return jsonify({"ok": False, "message": "Email and password are required."}), 400

    user = store.get_user(email)
    if not user or not check_password_hash(user.get("password_hash", ""), password):
        return jsonify({"ok": False, "message": "Invalid email or password."}), 401

    session["user_email"] = user["email"]
    session["user_name"] = user.get("name", user["email"].split("@")[0])
    session["user_role"] = user.get("role", "Analyst")
    return jsonify(
        {
            "ok": True,
            "user": {"email": user["email"], "name": session["user_name"], "role": session["user_role"]},
            "message": "Signed in successfully.",
        }
    )


@app.route("/api/auth/register", methods=["POST"])
def api_auth_register():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))

    if not name:
        return jsonify({"ok": False, "message": "Full name is required."}), 400
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"ok": False, "message": "Please enter a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"ok": False, "message": "Password must be at least 6 characters."}), 400
    if store.get_user(email):
        return jsonify({"ok": False, "message": "An account with this email already exists."}), 409

    user = {
        "email": email,
        "name": name,
        "password_hash": generate_password_hash(password),
        "role": "Analyst",
        "created_at": utc_now_iso(),
    }
    _, storage_used = store.save_user(user)
    session["user_email"] = user["email"]
    session["user_name"] = user["name"]
    session["user_role"] = user["role"]
    return jsonify(
        {
            "ok": True,
            "storage": storage_used,
            "user": {"email": user["email"], "name": user["name"], "role": user["role"]},
            "message": "Account created successfully.",
        }
    ), 201


@app.route("/api/auth/logout", methods=["POST"])
def api_auth_logout():
    session.clear()
    return jsonify({"ok": True, "message": "Signed out."})


@app.route("/api/auth/me")
def api_auth_me():
    user = get_current_user()
    if not user:
        return jsonify({"ok": False, "message": "Not signed in."}), 401
    return jsonify({"ok": True, "user": user})


# ==============================================================================
# HTML PAGE ROUTES (All templates live inside templates/ with inline CSS & JS)
# ==============================================================================


@app.route("/")
def page_dashboard():
    return render_template("index.html", active_page="dashboard")


@app.route("/validate")
def page_validate():
    return render_template("validate.html", active_page="validate")


@app.route("/distances")
def page_distances():
    return render_template("distances.html", active_page="distances")


@app.route("/map")
def page_map():
    return render_template("map.html", active_page="map")


@app.route("/records")
def page_records():
    return render_template("records.html", active_page="records")


@app.route("/aws")
def page_aws():
    return render_template("aws.html", active_page="aws")


# ==============================================================================
# REST API ENDPOINTS
# ==============================================================================


@app.route("/api/health")
def api_health():
    """Health check endpoint for Amazon EC2 / Load Balancer monitoring."""
    return jsonify(
        {
            "status": "healthy",
            "service": "CC0506 Geospatial Validation & Distance Pipeline",
            "timestamp": utc_now_iso(),
            "storage_mode": "dynamodb" if (aws.use_aws and aws.dynamodb_enabled) else "local",
            "boto3_available": BOTO3_AVAILABLE,
        }
    )


@app.route("/api/status")
def api_status():
    """Return high-level counts and AWS configuration status."""
    locs = store.list_locations()
    dists = store.list_distances()
    runs = store.list_runs()
    return jsonify(
        {
            "storage_mode": "dynamodb" if (aws.use_aws and aws.dynamodb_enabled) else "local",
            "region": AWS_REGION,
            "use_aws": USE_AWS,
            "boto3_available": BOTO3_AVAILABLE,
            "sns_configured": bool(SNS_TOPIC_ARN and USE_AWS and BOTO3_AVAILABLE),
            "s3_configured": bool(S3_BUCKET_NAME and USE_AWS and BOTO3_AVAILABLE),
            "tables": {
                "locations": DYNAMODB_LOCATIONS_TABLE,
                "distances": DYNAMODB_DISTANCES_TABLE,
                "runs": DYNAMODB_RUNS_TABLE,
            },
            "counts": {
                "valid_locations": len(locs),
                "flagged_invalid": len(store.flagged_records),
                "computed_distances": len(dists),
                "validation_runs": len(runs),
                "sns_alerts": len(store.sns_logs),
            },
        }
    )


@app.route("/api/dashboard")
def api_dashboard():
    """Aggregated payload for the executive dashboard page."""
    locs = store.list_locations()
    dists = store.list_distances()
    runs = store.list_runs()
    flagged = list(store.flagged_records)

    total_checked = sum(r.get("total_records", 0) for r in runs)
    total_valid_runs = sum(r.get("valid_count", 0) for r in runs)
    latest_run = runs[0] if runs else None

    warning_locs = [l for l in locs if l.get("warnings")]
    top_distances = sorted(dists, key=lambda d: d.get("distance_km", 0), reverse=True)[:5]
    nearest_distances = sorted(dists, key=lambda d: d.get("distance_km", 0))[:5]

    return jsonify(
        {
            "summary": {
                "valid_locations": len(locs),
                "flagged_invalid": len(flagged),
                "warning_locations": len(warning_locs),
                "computed_distances": len(dists),
                "validation_runs": len(runs),
                "pass_rate": round((len(locs) / (len(locs) + len(flagged))) * 100, 1)
                if (len(locs) + len(flagged))
                else 0.0,
                "total_checked_all_runs": total_checked,
                "total_valid_all_runs": total_valid_runs,
                "max_distance_km": max((d.get("distance_km", 0) for d in dists), default=0.0),
                "avg_distance_km": round(sum(d.get("distance_km", 0) for d in dists) / len(dists), 2)
                if dists
                else 0.0,
            },
            "locations": locs,
            "flagged_records": flagged[:8],
            "top_distances": top_distances,
            "nearest_distances": nearest_distances,
            "recent_runs": runs[:5],
            "latest_run": latest_run,
            "recent_sns": store.sns_logs[:4],
            "storage_mode": "dynamodb" if (aws.use_aws and aws.dynamodb_enabled) else "local",
        }
    )


@app.route("/api/locations", methods=["GET"])
def api_get_locations():
    locs = store.list_locations()
    return jsonify(
        {
            "locations": locs,
            "flagged_records": store.flagged_records,
            "count": len(locs),
            "flagged_count": len(store.flagged_records),
            "storage_mode": "dynamodb" if (aws.use_aws and aws.dynamodb_enabled) else "local",
        }
    )


@app.route("/api/locations", methods=["POST"])
def api_add_location():
    payload = request.get_json(silent=True) or {}
    existing_ids = {l["location_id"] for l in store.list_locations()}
    validated = validate_location_record(payload, seen_ids=existing_ids)
    save_if_valid = payload.get("save_if_valid", True)

    if not validated["is_valid"]:
        store.flagged_records.insert(0, validated)
        alert = aws.publish_sns_alert(
            subject="[CC0506] Invalid Coordinate Rejected",
            message=f"Rejected record {validated['location_id']} ({validated['name']}): {'; '.join(validated['errors'])}",
            attributes={"event": "invalid_location", "location_id": validated["location_id"]},
        )
        return (
            jsonify(
                {
                    "ok": False,
                    "record": validated,
                    "sns_alert": alert,
                    "message": "Record failed coordinate validation and was flagged.",
                }
            ),
            400,
        )

    storage_used = "none"
    if save_if_valid:
        _, storage_used = store.save_location(validated)

    return (
        jsonify(
            {
                "ok": True,
                "record": validated,
                "storage": storage_used,
                "message": f"Location '{validated['name']}' validated and stored ({storage_used}).",
            }
        ),
        201,
    )


@app.route("/api/locations/<location_id>", methods=["PUT"])
def api_update_location(location_id: str):
    payload = request.get_json(silent=True) or {}
    payload["location_id"] = location_id
    validated = validate_location_record(payload)
    if not validated["is_valid"]:
        return (
            jsonify({"ok": False, "record": validated, "message": "Updated coordinates failed validation."}),
            400,
        )
    _, storage_used = store.save_location(validated)
    return jsonify({"ok": True, "record": validated, "storage": storage_used, "message": "Location updated."})


@app.route("/api/locations/<location_id>", methods=["DELETE"])
def api_delete_location(location_id: str):
    deleted = store.delete_location(location_id)
    if not deleted:
        return jsonify({"ok": False, "message": f"Location '{location_id}' not found."}), 404
    return jsonify({"ok": True, "message": f"Deleted location '{location_id}'."})


@app.route("/api/validate", methods=["POST"])
def api_validate_batch():
    """
    Validate a batch of records provided as JSON array, CSV string, or JSON string.
    Optionally saves clean records to DynamoDB/local store and publishes an SNS alert
    if malformed coordinates are detected.
    """
    payload = request.get_json(silent=True) or {}
    raw_records = payload.get("records")
    raw_csv = payload.get("csv_text")
    save_valid = bool(payload.get("save_valid", True))
    replace_flagged = bool(payload.get("replace_flagged", False))
    notify_sns = bool(payload.get("notify_sns", True))
    source = str(payload.get("source", "batch_input"))

    if isinstance(raw_csv, str) and raw_csv.strip():
        records = parse_csv_text(raw_csv)
    elif isinstance(raw_records, list):
        records = raw_records
    else:
        return jsonify({"ok": False, "message": "Provide 'records' (JSON list) or 'csv_text'."}), 400

    if not records:
        return jsonify({"ok": False, "message": "No location records found in input."}), 400

    result = validate_batch(records, source=source)
    storage_used = "none"

    if save_valid:
        for rec in result["valid_records"]:
            _, storage_used = store.save_location(rec)

    if replace_flagged:
        store.flagged_records = result["invalid_records"]
    else:
        store.flagged_records = result["invalid_records"] + store.flagged_records
        store.flagged_records = store.flagged_records[:200]

    sns_alert = None
    if notify_sns and result["run"]["invalid_count"] > 0:
        bad_ids = ", ".join(r["location_id"] for r in result["invalid_records"][:6])
        sns_alert = aws.publish_sns_alert(
            subject=f"[CC0506] {result['run']['invalid_count']} Invalid Coordinate(s) Flagged",
            message=(
                f"Validation run {result['run']['run_id']} ({source}) completed.\n"
                f"Total: {result['run']['total_records']} | Valid: {result['run']['valid_count']} | "
                f"Invalid: {result['run']['invalid_count']} | Warnings: {result['run']['warning_count']}\n"
                f"Flagged IDs: {bad_ids}"
            ),
            attributes={"run_id": result["run"]["run_id"], "invalid_count": str(result["run"]["invalid_count"])},
        )
        result["run"]["sns_alert_id"] = sns_alert["alert_id"]
        result["run"]["sns_mode"] = sns_alert["mode"]

    store.save_run(result["run"])

    return jsonify(
        {
            "ok": True,
            "storage": storage_used,
            "sns_alert": sns_alert,
            **result,
        }
    )


@app.route("/api/upload", methods=["POST"])
def api_upload_file():
    """Handle CSV or JSON file upload, validate every row, and persist valid entries."""
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"ok": False, "message": "Please select a CSV or JSON file."}), 400

    filename = file.filename
    save_valid = request.form.get("save_valid", "true").lower() == "true"
    raw_bytes = file.read()

    try:
        content = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return jsonify({"ok": False, "message": "File must be UTF-8 encoded text (CSV or JSON)."}), 400

    if filename.lower().endswith(".json"):
        try:
            parsed = json.loads(content)
            records = parsed if isinstance(parsed, list) else parsed.get("locations", parsed.get("records", []))
            if not isinstance(records, list):
                raise ValueError("JSON must be an array of location objects or contain a 'locations' list.")
        except Exception as exc:
            return jsonify({"ok": False, "message": f"Invalid JSON file: {exc}"}), 400
    elif filename.lower().endswith(".csv"):
        records = parse_csv_text(content)
    else:
        return jsonify({"ok": False, "message": "Supported formats: .csv and .json"}), 400

    if not records:
        return jsonify({"ok": False, "message": "Uploaded file contained no records."}), 400

    result = validate_batch(records, source=f"upload:{filename}")
    storage_used = "none"
    if save_valid:
        for rec in result["valid_records"]:
            _, storage_used = store.save_location(rec)

    store.flagged_records = result["invalid_records"] + store.flagged_records
    store.flagged_records = store.flagged_records[:200]

    sns_alert = None
    if result["run"]["invalid_count"] > 0:
        sns_alert = aws.publish_sns_alert(
            subject=f"[CC0506] File Upload Alert: {result['run']['invalid_count']} Invalid Row(s)",
            message=(
                f"Uploaded '{filename}' processed.\n"
                f"Valid: {result['run']['valid_count']} | Invalid: {result['run']['invalid_count']} | "
                f"Warnings: {result['run']['warning_count']}"
            ),
            attributes={"filename": filename, "invalid_count": str(result["run"]["invalid_count"])},
        )
        result["run"]["sns_alert_id"] = sns_alert["alert_id"]
        result["run"]["sns_mode"] = sns_alert["mode"]

    store.save_run(result["run"])
    return jsonify({"ok": True, "filename": filename, "storage": storage_used, "sns_alert": sns_alert, **result})


@app.route("/api/sample/load", methods=["POST"])
def api_load_sample():
    """Reload the built-in mixed dataset (valid + intentionally malformed records)."""
    result = validate_batch(SAMPLE_MIXED_DATASET, source="sample_mixed_dataset")
    storage_used = "local"
    for rec in result["valid_records"]:
        _, storage_used = store.save_location(rec)
    store.flagged_records = result["invalid_records"]

    dist_data = compute_distance_records(
        result["valid_records"],
        mode="reference",
        reference_id="LOC-001",
        threshold_km=DEFAULT_ALERT_THRESHOLD_KM,
    )
    for pair in dist_data["pairs"]:
        store.save_distance(pair)

    sns_alert = aws.publish_sns_alert(
        subject="[CC0506] Sample Mixed Dataset Validated",
        message=(
            f"Loaded {len(SAMPLE_MIXED_DATASET)} test rows: "
            f"{result['run']['valid_count']} valid, {result['run']['invalid_count']} malformed."
        ),
        attributes={"source": "sample_mixed_dataset"},
    )
    result["run"]["sns_alert_id"] = sns_alert["alert_id"]
    result["run"]["sns_mode"] = sns_alert["mode"]
    store.save_run(result["run"])

    return jsonify(
        {
            "ok": True,
            "storage": storage_used,
            "sns_alert": sns_alert,
            "distances_computed": len(dist_data["pairs"]),
            **result,
        }
    )


@app.route("/api/data/clear", methods=["POST"])
def api_clear_data():
    """Clear local/in-memory session data (does not wipe remote DynamoDB tables by default)."""
    store.clear_local()
    return jsonify({"ok": True, "message": "Cleared local workspace data."})


@app.route("/api/distances", methods=["GET"])
def api_get_distances():
    locs = store.list_locations()
    dists = store.list_distances()
    # Build quick matrix for up to 20 points
    matrix_data = compute_distance_records(locs, mode="pairwise", threshold_km=DEFAULT_ALERT_THRESHOLD_KM)
    return jsonify(
        {
            "distances": dists,
            "locations": locs,
            "matrix": matrix_data["matrix"],
            "default_threshold_km": DEFAULT_ALERT_THRESHOLD_KM,
            "count": len(dists),
        }
    )


@app.route("/api/distances/compute", methods=["POST"])
def api_compute_distances():
    """Compute Haversine distances (reference-point or pairwise) and optionally store in DynamoDB."""
    payload = request.get_json(silent=True) or {}
    mode = payload.get("mode", "reference")
    reference_id = payload.get("reference_id")
    save_results = bool(payload.get("save", True))
    notify_threshold = bool(payload.get("notify_threshold", False))
    raw_threshold = payload.get("threshold_km", DEFAULT_ALERT_THRESHOLD_KM)
    try:
        threshold_km = float(raw_threshold) if raw_threshold not in (None, "") else None
    except (ValueError, TypeError):
        threshold_km = None

    locs = store.list_locations()
    if len(locs) < 2:
        return jsonify({"ok": False, "message": "Need at least 2 valid locations to calculate distances."}), 400

    result = compute_distance_records(locs, mode=mode, reference_id=reference_id, threshold_km=threshold_km)
    storage_used = "none"
    if save_results:
        for pair in result["pairs"]:
            _, storage_used = store.save_distance(pair)

    sns_alert = None
    exceeded_count = result["stats"].get("threshold_exceeded_count", 0)
    if notify_threshold and threshold_km is not None and exceeded_count > 0:
        longest = max(result["pairs"], key=lambda p: p["distance_km"])
        sns_alert = aws.publish_sns_alert(
            subject=f"[CC0506] Distance Threshold Exceeded ({exceeded_count} pair(s))",
            message=(
                f"{exceeded_count} computed route(s) exceed {threshold_km:,.0f} km.\n"
                f"Longest: {longest['from_name']} → {longest['to_name']} = {longest['distance_km']:,.2f} km."
            ),
            attributes={"threshold_km": str(threshold_km), "exceeded": str(exceeded_count)},
        )

    return jsonify(
        {
            "ok": True,
            "mode": mode,
            "reference_id": reference_id,
            "threshold_km": threshold_km,
            "storage": storage_used,
            "sns_alert": sns_alert,
            **result,
        }
    )


@app.route("/api/distances/<distance_id>", methods=["DELETE"])
def api_delete_distance(distance_id: str):
    deleted = store.delete_distance(distance_id)
    if not deleted:
        return jsonify({"ok": False, "message": f"Distance record '{distance_id}' not found."}), 404
    return jsonify({"ok": True, "message": f"Deleted distance '{distance_id}'."})


@app.route("/api/runs", methods=["GET"])
def api_get_runs():
    return jsonify({"runs": store.list_runs(), "sns_logs": store.sns_logs})


# ==============================================================================
# EXPORT ENDPOINTS (GeoJSON, CSV, Standalone Map HTML)
# ==============================================================================


@app.route("/api/export/geojson")
def api_export_geojson():
    locs = store.list_locations()
    dists = store.list_distances()
    features: list[dict[str, Any]] = []

    for loc in locs:
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [float(loc["longitude"]), float(loc["latitude"])],
                },
                "properties": {
                    "location_id": loc["location_id"],
                    "name": loc["name"],
                    "category": loc.get("category", "General"),
                    "notes": loc.get("notes", ""),
                    "status": loc.get("status", "VALID"),
                    "warnings": loc.get("warnings", []),
                },
            }
        )

    for d in dists[:100]:
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [float(d["from_lng"]), float(d["from_lat"])],
                        [float(d["to_lng"]), float(d["to_lat"])],
                    ],
                },
                "properties": {
                    "distance_id": d["distance_id"],
                    "from_name": d["from_name"],
                    "to_name": d["to_name"],
                    "distance_km": d["distance_km"],
                    "bearing_deg": d.get("bearing_deg"),
                },
            }
        )

    geojson = {"type": "FeatureCollection", "name": "CC0506_Geospatial_Export", "features": features}
    return Response(
        json.dumps(geojson, indent=2),
        mimetype="application/geo+json",
        headers={"Content-Disposition": "attachment; filename=cc0506_locations.geojson"},
    )


@app.route("/api/export/csv")
def api_export_csv():
    kind = request.args.get("type", "locations")
    output = io.StringIO()
    writer = csv.writer(output)

    if kind == "distances":
        writer.writerow(["distance_id", "from_id", "from_name", "to_id", "to_name", "distance_km", "distance_miles", "bearing_deg", "compass_direction", "midpoint_lat", "midpoint_lng", "computed_at"])
        for d in store.list_distances():
            writer.writerow([
                d.get("distance_id"), d.get("from_id"), d.get("from_name"),
                d.get("to_id"), d.get("to_name"), d.get("distance_km"),
                d.get("distance_miles"), d.get("bearing_deg"), d.get("compass_direction"),
                d.get("midpoint_lat"), d.get("midpoint_lng"), d.get("computed_at"),
            ])
        filename = "cc0506_distances.csv"
    else:
        writer.writerow(["location_id", "name", "latitude", "longitude", "category", "status", "warnings", "notes", "validated_at"])
        for l in store.list_locations():
            writer.writerow([
                l.get("location_id"), l.get("name"), l.get("latitude"), l.get("longitude"),
                l.get("category"), l.get("status"), "; ".join(l.get("warnings", [])),
                l.get("notes"), l.get("validated_at"),
            ])
        filename = "cc0506_clean_locations.csv"

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ==============================================================================
# AWS DIAGNOSTICS & CONFIGURATION ENDPOINTS
# ==============================================================================


@app.route("/api/aws/test-dynamodb", methods=["POST"])
def api_aws_test_dynamodb():
    return jsonify(aws.test_dynamodb())


@app.route("/api/aws/test-sns", methods=["POST"])
def api_aws_test_sns():
    payload = request.get_json(silent=True) or {}
    subject = payload.get("subject", "[CC0506] Test Notification from Flask Backend")
    message = payload.get(
        "message",
        f"Hello from CC0506 Geospatial Pipeline! Timestamp: {utc_now_iso()}. Valid records: {len(store.locations)}.",
    )
    alert = aws.publish_sns_alert(subject=subject, message=message, attributes={"test": "true"})
    return jsonify({"ok": True, "alert": alert})


@app.route("/api/aws/backup-s3", methods=["POST"])
def api_aws_backup_s3():
    snapshot = {
        "project": "CC0506",
        "exported_at": utc_now_iso(),
        "locations": store.list_locations(),
        "distances": store.list_distances(),
        "runs": store.list_runs(),
    }
    return jsonify(aws.backup_to_s3(snapshot))


@app.route("/api/aws/config-info")
def api_aws_config_info():
    """Return non-secret AWS config metadata, DynamoDB schemas, and least-privilege IAM policy."""
    iam_policy = {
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
                    "dynamodb:BatchWriteItem",
                ],
                "Resource": [
                    f"arn:aws:dynamodb:{AWS_REGION}:<ACCOUNT_ID>:table/{DYNAMODB_LOCATIONS_TABLE}",
                    f"arn:aws:dynamodb:{AWS_REGION}:<ACCOUNT_ID>:table/{DYNAMODB_DISTANCES_TABLE}",
                    f"arn:aws:dynamodb:{AWS_REGION}:<ACCOUNT_ID>:table/{DYNAMODB_RUNS_TABLE}",
                    f"arn:aws:dynamodb:{AWS_REGION}:<ACCOUNT_ID>:table/{DYNAMODB_USERS_TABLE}",
                ],
            },
            {
                "Sid": "CC0506SNSPublish",
                "Effect": "Allow",
                "Action": ["sns:Publish", "sns:GetTopicAttributes"],
                "Resource": f"arn:aws:sns:{AWS_REGION}:<ACCOUNT_ID>:CC0506-Alerts",
            },
            {
                "Sid": "CC0506OptionalS3Backup",
                "Effect": "Allow",
                "Action": ["s3:PutObject", "s3:GetObject", "s3:ListBucket"],
                "Resource": [
                    "arn:aws:s3:::cc0506-geospatial-backups-<ACCOUNT_ID>",
                    "arn:aws:s3:::cc0506-geospatial-backups-<ACCOUNT_ID>/*",
                ],
            },
        ],
    }

    return jsonify(
        {
            "region": AWS_REGION,
            "use_aws": USE_AWS,
            "boto3_available": BOTO3_AVAILABLE,
            "storage_mode": "dynamodb" if (aws.use_aws and aws.dynamodb_enabled) else "local",
            "sns_topic_arn_set": bool(SNS_TOPIC_ARN),
            "sns_topic_arn_preview": SNS_TOPIC_ARN if SNS_TOPIC_ARN else "Not configured",
            "s3_bucket_set": bool(S3_BUCKET_NAME),
            "s3_bucket_preview": S3_BUCKET_NAME if S3_BUCKET_NAME else "Not configured",
            "tables": [
                {
                    "name": DYNAMODB_LOCATIONS_TABLE,
                    "partition_key": "location_id (String)",
                    "sort_key": "None",
                    "capacity": "On-demand (Pay-per-request)",
                    "purpose": "Stores validated clean geospatial location records.",
                },
                {
                    "name": DYNAMODB_DISTANCES_TABLE,
                    "partition_key": "distance_id (String)",
                    "sort_key": "None",
                    "capacity": "On-demand (Pay-per-request)",
                    "purpose": "Stores computed Haversine distances, bearings, and midpoints.",
                },
                {
                    "name": DYNAMODB_RUNS_TABLE,
                    "partition_key": "run_id (String)",
                    "sort_key": "None",
                    "capacity": "On-demand (Pay-per-request)",
                    "purpose": "Stores validation batch audit history and SNS alert metadata.",
                },
                {
                    "name": DYNAMODB_USERS_TABLE,
                    "partition_key": "email (String)",
                    "sort_key": "None",
                    "capacity": "On-demand (Pay-per-request)",
                    "purpose": "Stores registered GEONEX user accounts with hashed passwords.",
                },
            ],
            "iam_policy": iam_policy,
            "sns_logs": store.sns_logs[:20],
        }
    )


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug_mode = os.getenv("FLASK_DEBUG", "true").strip().lower() in {"1", "true", "yes"}
    print(f"Starting CC0506 Geospatial Pipeline on http://127.0.0.1:{port} (AWS mode: {USE_AWS})")
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
