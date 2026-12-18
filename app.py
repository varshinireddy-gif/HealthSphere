"""
HealthSphere AI - Intelligent Patient Triage and Emergency Alert Platform
Backend Application (Python Flask + AWS Boto3 + NLP Fallback + SMTP Alerts)

All credentials and sensitive configurations are loaded from environment variables
or an attached AWS IAM Role (when deployed on Amazon EC2). Never hardcode keys.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage
import html
import json
import logging
import os
import re
import smtplib
import threading
import uuid

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from dotenv import load_dotenv
from flask import Flask, jsonify, make_response, render_template, request

# Load environment variables from .env if present (local development)
load_dotenv()

# Prevent empty env vars from shadowing EC2 IAM instance profile credentials
for _env_key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
    if os.environ.get(_env_key) == "":
        os.environ.pop(_env_key, None)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("healthsphere")

SEVERITY_LEVELS = ("Low", "Medium", "High", "Critical")
SEVERITY_RANK = {level: idx + 1 for idx, level in enumerate(SEVERITY_LEVELS)}

# Deterministic clinical symptom rules for NLP pre-screening and AI fallback.
SYMPTOM_RULES = [
    # --- CRITICAL (Immediate emergency response) ---
    {
        "symptom": "Chest Pain / Pressure",
        "severity": "Critical",
        "patterns": [
            r"\bchest\s*(pain|tightness|pressure|heaviness|discomfort|burning)\b",
            r"\bpain\s*in\s*(my\s*)?chest\b",
            r"\bheart\s*attack\b",
        ],
        "red_flag": "Potential acute coronary syndrome or cardiac emergency",
        "guidance": [
            "Call emergency services (911 or local emergency number) immediately.",
            "Stop all physical activity and sit or rest in a comfortable position.",
            "Do not drive yourself to the hospital.",
            "If prescribed nitroglycerin or advised by emergency dispatch for aspirin, follow medical guidance.",
        ],
    },
    {
        "symptom": "Severe Breathing Difficulty",
        "severity": "Critical",
        "patterns": [
            r"\b(can'?t|cannot|unable\s*to|hard\s*to|difficulty)\s*breath(e|ing)\b",
            r"\bshortness\s*of\s*breath\b",
            r"\bgasping\s*(for\s*air)?\b",
            r"\bbreathless(ness)?\b",
            r"\bsuffocating\b",
            r"\bblue\s*lips\b",
        ],
        "red_flag": "Acute respiratory distress or hypoxia risk",
        "guidance": [
            "Seek emergency medical care immediately (call 911).",
            "Sit upright to ease breathing and loosen tight clothing around the neck/chest.",
            "Use a prescribed rescue inhaler if you have asthma/COPD while awaiting help.",
        ],
    },
    {
        "symptom": "Stroke Warning Signs",
        "severity": "Critical",
        "patterns": [
            r"\bface\s*droop(ing)?\b",
            r"\bslurred\s*speech\b",
            r"\bsudden\s*(numbness|weakness|paralysis)\b",
            r"\bone\s*side\s*(weakness|numb)\b",
            r"\bstroke\b",
        ],
        "red_flag": "Possible acute stroke (FAST warning signs detected)",
        "guidance": [
            "Call emergency services immediately; note the exact time symptoms started.",
            "Do not eat, drink, or take unprescribed medication.",
            "Keep the patient calm and lying slightly elevated on their side if drowsy.",
        ],
    },
    {
        "symptom": "Severe Bleeding or Trauma",
        "severity": "Critical",
        "patterns": [
            r"\bsevere\s*bleeding\b",
            r"\buncontrolled\s*bleeding\b",
            r"\bbleeding\s*heavily\b",
            r"\bprofuse\s*bleeding\b",
            r"\bsevere\s*head\s*(injury|trauma)\b",
        ],
        "red_flag": "Risk of hemorrhagic shock or major trauma",
        "guidance": [
            "Call emergency services immediately.",
            "Apply firm, continuous direct pressure to the wound using a clean cloth or sterile gauze.",
            "Do not remove soaked cloths; add fresh layers on top and keep the person warm.",
        ],
    },
    {
        "symptom": "Loss of Consciousness / Seizure",
        "severity": "Critical",
        "patterns": [
            r"\bunconscious(ness)?\b",
            r"\bunresponsive\b",
            r"\bpassed\s*out\b",
            r"\bfaint(ed|ing)\b",
            r"\bseizure(s)?\b",
            r"\bconvulsion(s)?\b",
        ],
        "red_flag": "Neurological emergency or hemodynamic instability",
        "guidance": [
            "Call emergency services immediately.",
            "Place the person gently on their side (recovery position) if breathing.",
            "Do not place anything in the person's mouth during a seizure.",
        ],
    },
    {
        "symptom": "Severe Allergic Reaction (Anaphylaxis)",
        "severity": "Critical",
        "patterns": [
            r"\banaphylaxis\b",
            r"\bthroat\s*swelling\b",
            r"\bswollen\s*(tongue|throat|lips)\b",
            r"\bsevere\s*allergic\s*reaction\b",
        ],
        "red_flag": "Airway compromise from potential anaphylaxis",
        "guidance": [
            "Call emergency services immediately.",
            "Use an epinephrine auto-injector (EpiPen) immediately if available.",
            "Lie flat with legs elevated unless breathing is difficult.",
        ],
    },
    {
        "symptom": "Self-Harm / Suicidal Crisis",
        "severity": "Critical",
        "patterns": [
            r"\bsuicid(e|al)\b",
            r"\bself[\s-]*harm\b",
            r"\bwant\s*to\s*die\b",
            r"\bend\s*my\s*life\b",
        ],
        "red_flag": "Immediate mental health and safety crisis",
        "guidance": [
            "Contact emergency services (911) or the Suicide & Crisis Lifeline (988 in US/Canada) immediately.",
            "Stay with someone you trust or reach out to a crisis counselor right away.",
            "Remove any harmful objects from your immediate surroundings.",
        ],
    },
    # --- HIGH (Urgent clinical evaluation needed) ---
    {
        "symptom": "High Fever",
        "severity": "High",
        "patterns": [
            r"\bhigh\s*fever\b",
            r"\b(10[3-9](?:\.\d+)?|110(?:\.0)?)\s*°?\s*f\b",
            r"\b(39\.[4-9]|4[0-2](?:\.\d+)?)\s*°?\s*c\b",
            r"\bfever\s*(above|over)\s*(103|39\.4)\b",
        ],
        "red_flag": "Markedly elevated body temperature requiring prompt medical evaluation",
        "guidance": [
            "Seek urgent medical care or same-day clinical evaluation.",
            "Stay hydrated with water or oral rehydration fluids.",
            "Watch closely for confusion, stiff neck, rash, or breathing trouble.",
        ],
    },
    {
        "symptom": "Severe Abdominal Pain",
        "severity": "High",
        "patterns": [
            r"\bsevere\s*(abdominal|stomach|belly)\s*pain\b",
            r"\bsharp\s*(abdominal|stomach)\s*pain\b",
            r"\bappendicitis\b",
        ],
        "red_flag": "Possible acute abdominal condition",
        "guidance": [
            "Seek prompt urgent care or emergency evaluation.",
            "Avoid taking pain relievers before a clinician evaluates severe abdominal pain if possible.",
            "Do not eat heavy meals until assessed.",
        ],
    },
    {
        "symptom": "Persistent Vomiting / Severe Dehydration",
        "severity": "High",
        "patterns": [
            r"\bpersistent\s*vomiting\b",
            r"\bvomiting\s*(blood|nonstop|continuously)\b",
            r"\bcan'?t\s*keep\s*(fluids|water|anything)\s*down\b",
            r"\bsevere\s*dehydration\b",
            r"\bcoughing\s*(up\s*)?blood\b",
        ],
        "red_flag": "Risk of severe dehydration or internal bleeding",
        "guidance": [
            "Seek urgent medical attention for intravenous fluids or clinical evaluation.",
            "Take small sips of oral rehydration solution if tolerated.",
        ],
    },
    {
        "symptom": "Confusion / Dizziness / Palpitations",
        "severity": "High",
        "patterns": [
            r"\bconfusion\b",
            r"\bdisorient(ed|ation)\b",
            r"\bsevere\s*dizziness\b",
            r"\bracing\s*heart\b",
            r"\bheart\s*palpitations\b",
            r"\bstiff\s*neck\b",
        ],
        "red_flag": "Potential neurological, metabolic, or arrhythmia concern",
        "guidance": [
            "Arrange urgent medical evaluation promptly.",
            "Sit or lie down safely to prevent falls.",
            "If accompanied by chest pain or fainting, call emergency services immediately.",
        ],
    },
    {
        "symptom": "Deep Burn or Wound",
        "severity": "High",
        "patterns": [
            r"\bdeep\s*(cut|wound|laceration)\b",
            r"\bsevere\s*burn\b",
            r"\bthird[\s-]*degree\s*burn\b",
        ],
        "red_flag": "Requires urgent wound care or surgical assessment",
        "guidance": [
            "Visit an urgent care clinic or emergency department for wound/burn care.",
            "Cover burns loosely with a clean, non-stick dressing; do not apply butter or ice.",
        ],
    },
    # --- MEDIUM (Same-day / clinic care recommended) ---
    {
        "symptom": "Fever / Chills",
        "severity": "Medium",
        "patterns": [
            r"\bfever\b",
            r"\bchills\b",
            r"\bhigh\s*temperature\b",
            r"\bbody\s*aches\b",
        ],
        "red_flag": None,
        "guidance": [
            "Monitor your temperature every 4 to 6 hours and rest adequately.",
            "Drink plenty of fluids such as water, clear broths, or electrolyte solutions.",
            "Consult a physician if fever exceeds 103°F (39.4°C) or lasts more than 3 days.",
        ],
    },
    {
        "symptom": "Persistent Cough / Sore Throat",
        "severity": "Medium",
        "patterns": [
            r"\bcough(ing)?\b",
            r"\bsore\s*throat\b",
            r"\bwheezing\b",
            r"\bcongestion\b",
        ],
        "red_flag": None,
        "guidance": [
            "Stay hydrated with warm liquids and rest your voice.",
            "Consider a primary care or telehealth visit if symptoms worsen or persist beyond 5 days.",
        ],
    },
    {
        "symptom": "Nausea / Diarrhea / Stomach Upset",
        "severity": "Medium",
        "patterns": [
            r"\bnausea\b",
            r"\bvomiting\b",
            r"\bdiarrhea\b",
            r"\bstomach\s*(pain|cramp|ache)\b",
        ],
        "red_flag": None,
        "guidance": [
            "Sip oral rehydration fluids frequently in small amounts.",
            "Stick to bland foods (toast, rice, bananas) once nausea subsides.",
            "Seek urgent care if unable to keep liquids down for 24 hours.",
        ],
    },
    {
        "symptom": "Moderate Pain / Swelling / Infection Signs",
        "severity": "Medium",
        "patterns": [
            r"\bear\s*(ache|pain)\b",
            r"\burinary\s*(pain|burning)\b",
            r"\bpainful\s*urination\b",
            r"\bsprain\b",
            r"\bswollen\s*(joint|ankle|knee)\b",
            r"\brash\b",
            r"\bmigraine\b",
        ],
        "red_flag": None,
        "guidance": [
            "Schedule an appointment with a healthcare provider for targeted assessment.",
            "Keep affected areas elevated or rested if swollen.",
        ],
    },
    # --- LOW (Self-care & routine monitoring) ---
    {
        "symptom": "Mild Headache",
        "severity": "Low",
        "patterns": [r"\bheadache\b", r"\bmild\s*head\s*pain\b"],
        "red_flag": None,
        "guidance": [
            "Rest in a quiet, dimly lit room and ensure adequate hydration.",
            "Seek medical advice if the headache becomes sudden/severe or is paired with fever or vision changes.",
        ],
    },
    {
        "symptom": "Mild Cold / Allergy Symptoms",
        "severity": "Low",
        "patterns": [
            r"\brunny\s*nose\b",
            r"\bsneezing\b",
            r"\bmild\s*cold\b",
            r"\ballergies\b",
            r"\bstuffy\s*nose\b",
        ],
        "red_flag": None,
        "guidance": [
            "Use saline nasal spray, rest, and stay well hydrated.",
            "Monitor for fever or shortness of breath.",
        ],
    },
    {
        "symptom": "Mild Fatigue / Minor Discomfort",
        "severity": "Low",
        "patterns": [
            r"\bfatigue\b",
            r"\btired(ness)?\b",
            r"\bmild\s*(pain|soreness|ache)\b",
            r"\bminor\s*(scrape|cut|bruise)\b",
        ],
        "red_flag": None,
        "guidance": [
            "Prioritize sleep, hydration, and balanced nutrition.",
            "Wash minor scrapes gently with clean water and keep covered.",
        ],
    },
]

NEGATION_PREFIX_RE = re.compile(
    r"\b(no|not|without|denies|denied|never|neither|absent|negative\s+for)\s+(?:\w+\s+){0,2}$",
    re.IGNORECASE,
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def to_dynamodb_safe(value):
    """Recursively convert Python floats into Decimals for DynamoDB."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_dynamodb_safe(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [to_dynamodb_safe(v) for v in value]
    return value


def from_dynamodb_safe(value):
    """Recursively convert DynamoDB Decimals back to native int/float."""
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, dict):
        return {k: from_dynamodb_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_dynamodb_safe(v) for v in value]
    return value


class AppConfig:
    """Centralized environment-driven configuration."""

    def __init__(self):
        self.flask_secret_key = os.getenv("FLASK_SECRET_KEY", "healthsphere-dev-secret-change-me")
        self.flask_debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
        self.port = int(os.getenv("PORT", "5000"))
        raw_origins = os.getenv(
            "CORS_ALLOWED_ORIGINS",
            "https://silly-sundae-fd820b.netlify.app,http://localhost:5000,http://127.0.0.1:5000,"
            "http://localhost:5500,http://127.0.0.1:5500,http://localhost:8080,http://127.0.0.1:8080",
        )
        self.cors_allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]

        self.aws_region = os.getenv("AWS_REGION", "us-east-1")
        self.aws_access_key_id = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
        self.aws_secret_access_key = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()

        self.bedrock_model_id = os.getenv(
            "BEDROCK_MODEL_ID", "anthropic.claude-3-haiku-20240307-v1:0"
        ).strip()
        self.lex_bot_id = os.getenv("LEX_BOT_ID", "").strip()
        self.lex_bot_alias_id = os.getenv("LEX_BOT_ALIAS_ID", "").strip()
        self.lex_locale_id = os.getenv("LEX_LOCALE_ID", "en_US").strip()
        self.sns_topic_arn = os.getenv("SNS_TOPIC_ARN", "").strip()

        self.patients_table = os.getenv("DYNAMODB_PATIENTS_TABLE", "HealthSphere_Patients")
        self.analyses_table = os.getenv("DYNAMODB_ANALYSES_TABLE", "HealthSphere_SymptomAnalyses")
        self.alerts_table = os.getenv("DYNAMODB_ALERTS_TABLE", "HealthSphere_EmergencyAlerts")
        self.history_table = os.getenv("DYNAMODB_HISTORY_TABLE", "HealthSphere_ConversationHistory")

        self.smtp_server = os.getenv("SMTP_SERVER", "").strip()
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"
        self.smtp_username = os.getenv("SMTP_USERNAME", "").strip()
        self.smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
        self.smtp_sender_email = os.getenv("SMTP_SENDER_EMAIL", self.smtp_username).strip()
        self.alert_recipient_email = os.getenv("ALERT_RECIPIENT_EMAIL", "").strip()


class AWSServiceManager:
    """Initializes and tracks Boto3 AWS service clients cleanly."""

    def __init__(self, config: AppConfig):
        self.config = config
        self.session = self._create_session()
        self.has_credentials = self._detect_credentials()

        self.bedrock = self._init_client("bedrock-runtime")
        self.lex = self._init_client("lexv2-runtime")
        self.sns = self._init_client("sns")
        self.dynamodb = self._init_resource("dynamodb")
        self._last_dynamodb_verified = False
        self._last_sns_verified = False

    def _create_session(self) -> boto3.Session:
        kwargs = {"region_name": self.config.aws_region}
        if self.config.aws_access_key_id and self.config.aws_secret_access_key:
            kwargs["aws_access_key_id"] = self.config.aws_access_key_id
            kwargs["aws_secret_access_key"] = self.config.aws_secret_access_key
        return boto3.Session(**kwargs)

    def _detect_credentials(self) -> bool:
        try:
            creds = self.session.get_credentials()
            return creds is not None and creds.get_frozen_credentials() is not None
        except Exception:
            return False

    def _init_client(self, service_name: str):
        try:
            return self.session.client(service_name)
        except Exception as exc:
            logger.warning("Failed to initialize %s client: %s", service_name, exc)
            return None

    def _init_resource(self, service_name: str):
        try:
            return self.session.resource(service_name)
        except Exception as exc:
            logger.warning("Failed to initialize %s resource: %s", service_name, exc)
            return None

    def status_summary(self, verify_live: bool = False) -> dict:
        dynamodb_verified = self._last_dynamodb_verified
        dynamodb_error = None
        sns_verified = self._last_sns_verified
        sns_error = None

        if verify_live:
            dynamodb_verified = False
            sns_verified = False
            if self.has_credentials:
                fast_cfg = BotoConfig(connect_timeout=2, read_timeout=2, retries={"max_attempts": 1})
                try:
                    ddb_client = self.session.client("dynamodb", config=fast_cfg)
                    required_tables = [
                        self.config.patients_table,
                        self.config.analyses_table,
                        self.config.alerts_table,
                        self.config.history_table,
                    ]
                    for tbl in required_tables:
                        resp = ddb_client.describe_table(TableName=tbl)
                        if resp.get("Table", {}).get("TableStatus") != "ACTIVE":
                            raise RuntimeError(f"Table {tbl} is not ACTIVE")
                    dynamodb_verified = True
                except Exception as exc:
                    dynamodb_error = str(exc)

                if self.config.sns_topic_arn:
                    try:
                        sns_client = self.session.client("sns", config=fast_cfg)
                        sns_client.get_topic_attributes(TopicArn=self.config.sns_topic_arn)
                        sns_verified = True
                    except Exception as exc:
                        sns_error = str(exc)
                else:
                    sns_error = "SNS_TOPIC_ARN not configured"
            self._last_dynamodb_verified = dynamodb_verified
            self._last_sns_verified = sns_verified

        return {
            "aws_region": self.config.aws_region,
            "aws_credentials_detected": self.has_credentials,
            "bedrock_configured": bool(self.bedrock and self.config.bedrock_model_id and self.has_credentials),
            "bedrock_model_id": self.config.bedrock_model_id,
            "lex_configured": bool(
                self.lex and self.config.lex_bot_id and self.config.lex_bot_alias_id and self.has_credentials
            ),
            "sns_configured": bool(sns_verified),
            "sns_verified": sns_verified,
            "sns_error": sns_error,
            "dynamodb_configured": bool(dynamodb_verified),
            "dynamodb_verified": dynamodb_verified,
            "dynamodb_error": dynamodb_error,
            "smtp_configured": bool(
                self.config.smtp_server and self.config.alert_recipient_email and self.config.smtp_sender_email
            ),
        }


class HealthSphereDataStore:
    """
    Persistence layer backed by Amazon DynamoDB with automatic thread-safe
    in-memory fallback when DynamoDB tables or credentials are unavailable.
    """

    def __init__(self, config: AppConfig, aws_mgr: AWSServiceManager):
        self.config = config
        self.aws = aws_mgr
        self._lock = threading.Lock()
        self._memory = {
            "patients": {},
            "analyses": [],
            "alerts": [],
            "history": [],
        }
        self.last_storage_mode = "dynamodb" if aws_mgr.has_credentials else "local_fallback"

    def _table(self, name: str):
        if not self.aws.dynamodb or not self.aws.has_credentials:
            return None
        return self.aws.dynamodb.Table(name)

    def save_patient(self, patient_data: dict) -> tuple[dict, str]:
        now = utc_now_iso()
        patient_id = patient_data.get("patient_id") or f"PAT-{uuid.uuid4().hex[:8].upper()}"
        record = {
            "patient_id": patient_id,
            "full_name": patient_data.get("full_name", "Anonymous Patient").strip() or "Anonymous Patient",
            "age": str(patient_data.get("age", "")).strip() or "Not specified",
            "gender": patient_data.get("gender", "Not specified").strip() or "Not specified",
            "contact": patient_data.get("contact", "").strip() or "Not provided",
            "known_conditions": patient_data.get("known_conditions", "").strip() or "None reported",
            "created_at": patient_data.get("created_at") or now,
            "updated_at": now,
        }

        table = self._table(self.config.patients_table)
        if table is not None:
            try:
                table.put_item(Item=to_dynamodb_safe(record))
                self.last_storage_mode = "dynamodb"
                return record, "dynamodb"
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB save_patient failed, using fallback: %s", exc)

        with self._lock:
            existing = self._memory["patients"].get(patient_id)
            if existing:
                record["created_at"] = existing.get("created_at", now)
            self._memory["patients"][patient_id] = record
        self.last_storage_mode = "local_fallback"
        return record, "local_fallback"

    def list_patients(self) -> list[dict]:
        table = self._table(self.config.patients_table)
        if table is not None:
            try:
                resp = table.scan(Limit=100)
                items = [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
                self.last_storage_mode = "dynamodb"
                return items
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB list_patients failed, using fallback: %s", exc)

        with self._lock:
            items = list(self._memory["patients"].values())
        items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        return items

    def get_patient(self, patient_id: str) -> dict | None:
        table = self._table(self.config.patients_table)
        if table is not None:
            try:
                resp = table.get_item(Key={"patient_id": patient_id})
                item = resp.get("Item")
                if item:
                    self.last_storage_mode = "dynamodb"
                    return from_dynamodb_safe(item)
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB get_patient failed, checking fallback: %s", exc)

        with self._lock:
            return self._memory["patients"].get(patient_id)

    def save_analysis(self, analysis: dict) -> str:
        table = self._table(self.config.analyses_table)
        if table is not None:
            try:
                table.put_item(Item=to_dynamodb_safe(analysis))
                self.last_storage_mode = "dynamodb"
                return "dynamodb"
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB save_analysis failed, using fallback: %s", exc)

        with self._lock:
            self._memory["analyses"].append(analysis)
        self.last_storage_mode = "local_fallback"
        return "local_fallback"

    def list_analyses(self, limit: int = 100) -> list[dict]:
        table = self._table(self.config.analyses_table)
        if table is not None:
            try:
                resp = table.scan(Limit=limit)
                items = [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                items.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
                self.last_storage_mode = "dynamodb"
                return items
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB list_analyses failed, using fallback: %s", exc)

        with self._lock:
            items = list(self._memory["analyses"])
        items.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return items[:limit]

    def save_alert(self, alert: dict) -> str:
        table = self._table(self.config.alerts_table)
        if table is not None:
            try:
                table.put_item(Item=to_dynamodb_safe(alert))
                self.last_storage_mode = "dynamodb"
                return "dynamodb"
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB save_alert failed, using fallback: %s", exc)

        with self._lock:
            self._memory["alerts"].append(alert)
        self.last_storage_mode = "local_fallback"
        return "local_fallback"

    def list_alerts(self, limit: int = 100) -> list[dict]:
        table = self._table(self.config.alerts_table)
        if table is not None:
            try:
                resp = table.scan(Limit=limit)
                items = [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                items.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
                self.last_storage_mode = "dynamodb"
                return items
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB list_alerts failed, using fallback: %s", exc)

        with self._lock:
            items = list(self._memory["alerts"])
        items.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return items[:limit]

    def acknowledge_alert(self, alert_id: str) -> bool:
        table = self._table(self.config.alerts_table)
        if table is not None:
            try:
                table.update_item(
                    Key={"alert_id": alert_id},
                    UpdateExpression="SET acknowledged = :ack, acknowledged_at = :ts",
                    ExpressionAttributeValues={":ack": True, ":ts": utc_now_iso()},
                )
                return True
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB acknowledge_alert failed, checking fallback: %s", exc)

        with self._lock:
            for alert in self._memory["alerts"]:
                if alert.get("alert_id") == alert_id:
                    alert["acknowledged"] = True
                    alert["acknowledged_at"] = utc_now_iso()
                    return True
        return False

    def save_message(self, entry: dict) -> str:
        table = self._table(self.config.history_table)
        if table is not None:
            try:
                table.put_item(Item=to_dynamodb_safe(entry))
                self.last_storage_mode = "dynamodb"
                return "dynamodb"
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB save_message failed, using fallback: %s", exc)

        with self._lock:
            self._memory["history"].append(entry)
        self.last_storage_mode = "local_fallback"
        return "local_fallback"

    def get_session_history(self, session_id: str) -> list[dict]:
        table = self._table(self.config.history_table)
        if table is not None:
            try:
                resp = table.query(KeyConditionExpression=Key("session_id").eq(session_id))
                items = [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                items.sort(key=lambda x: x.get("timestamp", ""))
                self.last_storage_mode = "dynamodb"
                return items
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB get_session_history failed, using fallback: %s", exc)

        with self._lock:
            items = [m for m in self._memory["history"] if m.get("session_id") == session_id]
        items.sort(key=lambda x: x.get("timestamp", ""))
        return items

    def list_all_history(self, limit: int = 250) -> list[dict]:
        table = self._table(self.config.history_table)
        if table is not None:
            try:
                resp = table.scan(Limit=limit)
                items = [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                items.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
                self.last_storage_mode = "dynamodb"
                return items
            except (ClientError, BotoCoreError, NoCredentialsError) as exc:
                logger.warning("DynamoDB list_all_history failed, using fallback: %s", exc)

        with self._lock:
            items = list(self._memory["history"])
        items.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return items[:limit]

    def clear_local_fallback(self) -> None:
        """Clear in-memory fallback records only (never wipes DynamoDB tables)."""
        with self._lock:
            self._memory = {
                "patients": {},
                "analyses": [],
                "alerts": [],
                "history": [],
            }


class TriageEngine:
    """
    Combines Amazon Lex V2 conversational NLU, Amazon Bedrock generative clinical
    reasoning, and deterministic negation-aware NLP fallback guidance.
    """

    def __init__(self, config: AppConfig, aws_mgr: AWSServiceManager):
        self.config = config
        self.aws = aws_mgr

    def analyze(self, message: str, session_id: str, patient: dict, history: list[dict]) -> dict:
        lex_result = self._call_lex_v2(message, session_id)
        nlp_result = self._nlp_fallback_analyze(message)
        bedrock_result = self._call_bedrock(message, patient, history, lex_result)

        if bedrock_result:
            merged = self._merge_safety_guardrails(bedrock_result, nlp_result, lex_result)
        else:
            merged = nlp_result
            merged["lex_intent"] = lex_result.get("intent_name")
            if lex_result.get("messages") and not merged["identified_symptoms"]:
                merged["triage_summary"] = " ".join(lex_result["messages"])
                merged["ai_source"] = "Amazon Lex V2 + NLP Fallback Engine"

        return merged

    def _call_lex_v2(self, text: str, session_id: str) -> dict:
        if not (
            self.aws.lex
            and self.aws.has_credentials
            and self.config.lex_bot_id
            and self.config.lex_bot_alias_id
        ):
            return {"used": False, "intent_name": None, "slots": {}, "messages": []}

        try:
            resp = self.aws.lex.recognize_text(
                botId=self.config.lex_bot_id,
                botAliasId=self.config.lex_bot_alias_id,
                localeId=self.config.lex_locale_id,
                sessionId=session_id,
                text=text,
            )
            session_state = resp.get("sessionState", {})
            intent = session_state.get("intent", {})
            messages = [m.get("content", "") for m in resp.get("messages", []) if m.get("content")]
            return {
                "used": True,
                "intent_name": intent.get("name"),
                "slots": intent.get("slots", {}),
                "messages": messages,
            }
        except (ClientError, BotoCoreError, NoCredentialsError) as exc:
            logger.warning("Amazon Lex V2 call failed, continuing without Lex: %s", exc)
            return {"used": False, "intent_name": None, "slots": {}, "messages": []}

    def _call_bedrock(self, message: str, patient: dict, history: list[dict], lex_result: dict) -> dict | None:
        if not (self.aws.bedrock and self.aws.has_credentials and self.config.bedrock_model_id):
            return None

        recent_turns = [
            f"{item.get('sender', 'patient').title()}: {item.get('message', '')}"
            for item in history[-6:]
        ]
        context_block = "\n".join(recent_turns) if recent_turns else "No prior conversation turns."

        system_prompt = (
            "You are HealthSphere AI, a clinical triage support assistant. "
            "Analyze the patient's reported symptoms safely and conservatively. "
            "Return ONLY valid JSON with keys: "
            "identified_symptoms (list of strings), "
            "severity (exactly one of: Low, Medium, High, Critical), "
            "confidence_score (integer 0-100), "
            "triage_summary (2-3 concise empathetic sentences explaining assessment), "
            "health_guidance (list of 3-5 clear, safe, actionable non-prescriptive steps), "
            "red_flags (list of warning signs to watch for), "
            "recommended_action (short clear next step). "
            "Always classify chest pain, severe breathing difficulty, stroke signs, severe bleeding, "
            "anaphylaxis, unconsciousness, or self-harm risk as Critical."
        )

        user_prompt = (
            f"Patient Profile: Name={patient.get('full_name')}, Age={patient.get('age')}, "
            f"Gender={patient.get('gender')}, Known Conditions={patient.get('known_conditions')}\n"
            f"Lex V2 Intent: {lex_result.get('intent_name') or 'N/A'}\n"
            f"Recent Conversation:\n{context_block}\n\n"
            f"Latest Patient Message: {message}"
        )

        try:
            response = self.aws.bedrock.converse(
                modelId=self.config.bedrock_model_id,
                system=[{"text": system_prompt}],
                messages=[{"role": "user", "content": [{"text": user_prompt}]}],
                inferenceConfig={"maxTokens": 650, "temperature": 0.2},
            )
            content_blocks = response.get("output", {}).get("message", {}).get("content", [])
            raw_text = "".join(block.get("text", "") for block in content_blocks).strip()
            parsed = self._extract_json_object(raw_text)
            if not parsed:
                return None

            severity = parsed.get("severity", "Medium")
            if severity not in SEVERITY_LEVELS:
                severity = "Medium"

            return {
                "identified_symptoms": parsed.get("identified_symptoms") or [],
                "severity": severity,
                "confidence_score": int(parsed.get("confidence_score", 85)),
                "triage_summary": parsed.get("triage_summary", "").strip(),
                "health_guidance": parsed.get("health_guidance") or [],
                "red_flags": parsed.get("red_flags") or [],
                "recommended_action": parsed.get("recommended_action", "Consult a healthcare professional."),
                "ai_source": f"Amazon Bedrock ({self.config.bedrock_model_id})",
                "fallback_used": False,
            }
        except (ClientError, BotoCoreError, NoCredentialsError, ValueError, KeyError) as exc:
            logger.warning("Amazon Bedrock invocation failed, falling back to NLP engine: %s", exc)
            return None

    @staticmethod
    def _extract_json_object(raw_text: str) -> dict | None:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE)
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return None

    def _merge_safety_guardrails(self, bedrock_res: dict, nlp_res: dict, lex_result: dict) -> dict:
        """Prevent AI under-triage when deterministic clinical red flags are present."""
        merged = dict(bedrock_res)
        merged["lex_intent"] = lex_result.get("intent_name")

        if SEVERITY_RANK.get(nlp_res["severity"], 1) > SEVERITY_RANK.get(merged["severity"], 1):
            merged["severity"] = nlp_res["severity"]
            merged["red_flags"] = list(dict.fromkeys(merged["red_flags"] + nlp_res["red_flags"]))
            if nlp_res["severity"] == "Critical":
                merged["recommended_action"] = "Seek immediate emergency medical attention (Call 911)."

        combined_symptoms = list(dict.fromkeys(merged["identified_symptoms"] + nlp_res["identified_symptoms"]))
        merged["identified_symptoms"] = combined_symptoms
        merged["requires_immediate_emergency"] = merged["severity"] == "Critical"
        return merged

    def _nlp_fallback_analyze(self, message: str) -> dict:
        text = message.strip()
        lowered = text.lower()

        matched_symptoms = []
        red_flags = []
        guidance_pool = []
        highest_severity = "Low"

        for rule in SYMPTOM_RULES:
            for pattern in rule["patterns"]:
                match = re.search(pattern, lowered, flags=re.IGNORECASE)
                if not match:
                    continue
                prefix = lowered[max(0, match.start() - 35):match.start()]
                if NEGATION_PREFIX_RE.search(prefix):
                    continue

                if rule["symptom"] not in matched_symptoms:
                    matched_symptoms.append(rule["symptom"])
                if rule.get("red_flag") and rule["red_flag"] not in red_flags:
                    red_flags.append(rule["red_flag"])
                for tip in rule["guidance"]:
                    if tip not in guidance_pool:
                        guidance_pool.append(tip)
                if SEVERITY_RANK[rule["severity"]] > SEVERITY_RANK[highest_severity]:
                    highest_severity = rule["severity"]
                break

        # Detect conversational greetings / general questions with no symptoms
        greeting_only = (
            not matched_symptoms
            and re.match(r"^(hi|hello|hey|good\s*(morning|afternoon|evening)|help|thanks?)\b", lowered)
        )

        if greeting_only:
            return {
                "identified_symptoms": [],
                "severity": "Low",
                "confidence_score": 90,
                "triage_summary": (
                    "Hello! I am HealthSphere AI (CareConnect AI). Please describe your symptoms, when they started, "
                    "or ask a general wellness question so I can assist you."
                ),
                "health_guidance": [
                    "Share specific symptoms such as fever, pain location, breathing changes, or duration.",
                    "Mention any relevant medical history or current medications.",
                    "If you are experiencing a life-threatening emergency, call 112 or 911 immediately.",
                ],
                "red_flags": [],
                "recommended_action": "Describe your current symptoms or ask a health question.",
                "requires_immediate_emergency": False,
                "ai_source": "NLP Fallback Engine",
                "fallback_used": True,
                "lex_intent": None,
            }

        # Handle general health education questions (hydration, sleep, wellness habits)
        if not matched_symptoms:
            education_topics = [
                (
                    r"\b(hydrat\w*|water|fluid\w*|drink\w*)\b",
                    "Hydration supports temperature regulation, circulation, digestion, and cognitive focus. "
                    "Fluid needs vary based on climate, activity level, and health conditions.",
                    [
                        "Drink water steadily throughout the day rather than waiting until you feel very thirsty.",
                        "Increase fluid intake during warm weather, exercise, or fever.",
                        "Consult a clinician if you have heart or kidney conditions that require fluid limits.",
                    ],
                ),
                (
                    r"\b(sleep|insomnia|bedtime|rest)\b",
                    "Consistent sleep supports immune function, mood stability, and cardiovascular recovery. "
                    "Adults generally benefit from 7 to 9 hours of restful sleep per night.",
                    [
                        "Keep a consistent sleep and wake time every day, including weekends.",
                        "Limit bright screens and caffeine for 4 to 6 hours before bedtime.",
                        "Speak with a doctor if persistent sleep trouble lasts several weeks.",
                    ],
                ),
                (
                    r"\b(wellness|habit|healthy|exercise|nutrition|diet)\b",
                    "Sustainable everyday wellness combines balanced nutrition, regular physical activity, "
                    "hydration, restorative sleep, and stress management.",
                    [
                        "Include whole grains, vegetables, fruits, and lean proteins in daily meals.",
                        "Aim for moderate movement most days of the week suited to your fitness level.",
                        "Schedule routine preventive checkups with a healthcare provider.",
                    ],
                ),
            ]
            for topic_re, summary_text, tips in education_topics:
                if re.search(topic_re, lowered, flags=re.IGNORECASE):
                    return {
                        "identified_symptoms": ["General Health Education"],
                        "severity": "Low",
                        "confidence_score": 88,
                        "triage_summary": summary_text,
                        "health_guidance": tips,
                        "red_flags": [],
                        "recommended_action": "Follow general wellness guidance or share specific symptoms for triage.",
                        "requires_immediate_emergency": False,
                        "ai_source": "NLP Fallback Engine",
                        "fallback_used": True,
                        "lex_intent": None,
                    }

        if not matched_symptoms:
            return {
                "identified_symptoms": ["General / Unspecified Symptom Inquiry"],
                "severity": "Low",
                "confidence_score": 68,
                "triage_summary": (
                    "I have recorded your message, though no high-risk clinical keywords were identified. "
                    "Please provide more details about what you are feeling, symptom severity (1-10), and duration."
                ),
                "health_guidance": [
                    "Describe exact symptoms (e.g., fever temperature, pain location, cough, dizziness).",
                    "Monitor your condition and stay hydrated while resting.",
                    "Seek medical attention promptly if new or severe symptoms develop.",
                ],
                "red_flags": ["Sudden chest pain", "Difficulty breathing", "Confusion or fainting"],
                "recommended_action": "Provide additional symptom details or consult a healthcare provider.",
                "requires_immediate_emergency": False,
                "ai_source": "NLP Fallback Engine",
                "fallback_used": True,
                "lex_intent": None,
            }

        action_by_severity = {
            "Critical": "EMERGENCY: Call 911 or proceed to the nearest emergency room immediately. Medical staff have been alerted.",
            "High": "URGENT: Seek prompt in-person urgent care or emergency evaluation today.",
            "Medium": "CLINICAL REVIEW: Schedule a same-day telehealth or primary care appointment and monitor closely.",
            "Low": "SELF-CARE: Manage with rest and hydration; consult a doctor if symptoms persist or worsen.",
        }

        symptom_list_str = ", ".join(matched_symptoms)
        summary_by_severity = {
            "Critical": (
                f"Critical symptoms detected ({symptom_list_str}). This requires immediate emergency medical attention. "
                "Automatic emergency notification protocols have been activated."
            ),
            "High": (
                f"High-priority symptoms detected ({symptom_list_str}). Prompt medical evaluation is strongly advised "
                "to prevent complications."
            ),
            "Medium": (
                f"Moderate symptoms identified ({symptom_list_str}). Supportive care and a timely clinical consultation "
                "are recommended."
            ),
            "Low": (
                f"Mild symptoms identified ({symptom_list_str}). Current indicators suggest low immediate risk, "
                "though you should continue monitoring for any changes."
            ),
        }

        confidence_by_severity = {"Critical": 96, "High": 89, "Medium": 84, "Low": 80}

        return {
            "identified_symptoms": matched_symptoms,
            "severity": highest_severity,
            "confidence_score": confidence_by_severity[highest_severity],
            "triage_summary": summary_by_severity[highest_severity],
            "health_guidance": guidance_pool[:5],
            "red_flags": red_flags,
            "recommended_action": action_by_severity[highest_severity],
            "requires_immediate_emergency": highest_severity == "Critical",
            "ai_source": "NLP Fallback Engine",
            "fallback_used": True,
            "lex_intent": None,
        }


class EmergencyAlertDispatcher:
    """Sends emergency alerts via Amazon SNS and SMTP email when Critical symptoms occur."""

    def __init__(self, config: AppConfig, aws_mgr: AWSServiceManager):
        self.config = config
        self.aws = aws_mgr

    def dispatch(self, patient: dict, analysis: dict, session_id: str) -> dict:
        alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"
        timestamp = utc_now_iso()

        sns_status, sns_message_id = self._send_sns_alert(alert_id, patient, analysis, timestamp)
        email_status = self._send_smtp_email(alert_id, patient, analysis, timestamp, session_id)

        return {
            "alert_id": alert_id,
            "analysis_id": analysis.get("analysis_id"),
            "patient_id": patient.get("patient_id"),
            "patient_name": patient.get("full_name"),
            "session_id": session_id,
            "severity": analysis.get("severity"),
            "symptoms": analysis.get("identified_symptoms", []),
            "summary": analysis.get("triage_summary", ""),
            "sns_status": sns_status,
            "sns_message_id": sns_message_id,
            "email_status": email_status,
            "recipient_email": self.config.alert_recipient_email or "Not configured",
            "acknowledged": False,
            "timestamp": timestamp,
        }

    def _send_sns_alert(self, alert_id: str, patient: dict, analysis: dict, timestamp: str) -> tuple[str, str | None]:
        if not (self.aws.sns and self.aws.has_credentials and self.config.sns_topic_arn):
            return "skipped_unconfigured", None

        symptoms_str = ", ".join(analysis.get("identified_symptoms", [])) or "Unspecified critical symptoms"
        payload = (
            f"HEALTHSPHERE AI - CRITICAL EMERGENCY TRIAGE ALERT\n"
            f"Alert ID: {alert_id}\n"
            f"Timestamp (UTC): {timestamp}\n"
            f"Patient: {patient.get('full_name')} (ID: {patient.get('patient_id')})\n"
            f"Age / Gender: {patient.get('age')} / {patient.get('gender')}\n"
            f"Contact: {patient.get('contact')}\n"
            f"Severity: {analysis.get('severity')}\n"
            f"Symptoms: {symptoms_str}\n"
            f"Summary: {analysis.get('triage_summary')}\n"
            f"Action: {analysis.get('recommended_action')}\n"
        )
        raw_name = str(patient.get("full_name") or "Patient").replace("\r", " ").replace("\n", " ")
        ascii_name = raw_name.encode("ascii", "ignore").decode("ascii").strip() or "Patient"
        subject = f"[CRITICAL ALERT] HealthSphere AI - {ascii_name}"[:99]
        try:
            resp = self.aws.sns.publish(
                TopicArn=self.config.sns_topic_arn,
                Subject=subject,
                Message=payload,
            )
            return "sent", resp.get("MessageId")
        except (ClientError, BotoCoreError, NoCredentialsError) as exc:
            logger.error("Amazon SNS publish failed: %s", exc)
            return f"failed: {exc}", None

    def _send_smtp_email(
        self, alert_id: str, patient: dict, analysis: dict, timestamp: str, session_id: str
    ) -> str:
        if not (
            self.config.smtp_server
            and self.config.smtp_sender_email
            and self.config.alert_recipient_email
        ):
            return "skipped_unconfigured"

        symptoms_str = ", ".join(analysis.get("identified_symptoms", [])) or "Critical symptoms"
        red_flags_str = ", ".join(analysis.get("red_flags", [])) or "Critical emergency indicators"

        msg = EmailMessage()
        msg["Subject"] = f"[URGENT CRITICAL ALERT] Patient Triage: {patient.get('full_name')} ({alert_id})"
        msg["From"] = self.config.smtp_sender_email
        msg["To"] = self.config.alert_recipient_email

        plain_body = (
            f"HealthSphere AI Emergency Alert\n"
            f"================================\n"
            f"Alert ID: {alert_id}\n"
            f"Session ID: {session_id}\n"
            f"Timestamp: {timestamp}\n"
            f"Patient Name: {patient.get('full_name')}\n"
            f"Patient ID: {patient.get('patient_id')}\n"
            f"Age / Gender: {patient.get('age')} / {patient.get('gender')}\n"
            f"Contact: {patient.get('contact')}\n"
            f"Known Conditions: {patient.get('known_conditions')}\n"
            f"Severity Classification: {analysis.get('severity')}\n"
            f"Identified Symptoms: {symptoms_str}\n"
            f"Red Flags: {red_flags_str}\n"
            f"Triage Summary: {analysis.get('triage_summary')}\n"
            f"Recommended Action: {analysis.get('recommended_action')}\n"
        )
        html_body = f"""
        <html>
          <body style="font-family: Arial, sans-serif; color: #1e293b; background: #f8fafc; padding: 20px;">
            <div style="max-width: 620px; margin: auto; background: #ffffff; border-radius: 12px; border: 2px solid #dc2626; overflow: hidden;">
              <div style="background: #dc2626; color: #ffffff; padding: 16px 24px;">
                <h2 style="margin: 0;">CRITICAL TRIAGE ALERT — HealthSphere AI</h2>
                <p style="margin: 4px 0 0; font-size: 13px;">Alert ID: {html.escape(str(alert_id))} | {html.escape(str(timestamp))}</p>
              </div>
              <div style="padding: 20px 24px;">
                <p><strong>Patient:</strong> {html.escape(str(patient.get('full_name')))} ({html.escape(str(patient.get('patient_id')))})</p>
                <p><strong>Demographics:</strong> Age {html.escape(str(patient.get('age')))} | {html.escape(str(patient.get('gender')))} | Contact: {html.escape(str(patient.get('contact')))}</p>
                <p><strong>Known Conditions:</strong> {html.escape(str(patient.get('known_conditions')))}</p>
                <p><strong>Severity:</strong> <span style="color: #dc2626; font-weight: bold;">CRITICAL</span></p>
                <p><strong>Identified Symptoms:</strong> {html.escape(symptoms_str)}</p>
                <p><strong>Red Flags:</strong> {html.escape(red_flags_str)}</p>
                <p><strong>Clinical Summary:</strong> {html.escape(str(analysis.get('triage_summary')))}</p>
                <p><strong>Recommended Immediate Action:</strong> {html.escape(str(analysis.get('recommended_action')))}</p>
              </div>
            </div>
          </body>
        </html>
        """
        msg.set_content(plain_body)
        msg.add_alternative(html_body, subtype="html")

        try:
            if self.config.smtp_port == 465 and not self.config.smtp_use_tls:
                with smtplib.SMTP_SSL(self.config.smtp_server, self.config.smtp_port, timeout=10) as smtp:
                    if self.config.smtp_username and self.config.smtp_password:
                        smtp.login(self.config.smtp_username, self.config.smtp_password)
                    smtp.send_message(msg)
            else:
                with smtplib.SMTP(self.config.smtp_server, self.config.smtp_port, timeout=10) as smtp:
                    if self.config.smtp_use_tls:
                        smtp.starttls()
                    if self.config.smtp_username and self.config.smtp_password:
                        smtp.login(self.config.smtp_username, self.config.smtp_password)
                    smtp.send_message(msg)
            return "sent"
        except Exception as exc:
            logger.error("SMTP email alert failed: %s", exc)
            return f"failed: {exc}"


# Initialize Application & Core Services
config = AppConfig()
aws_manager = AWSServiceManager(config)
data_store = HealthSphereDataStore(config, aws_manager)
triage_engine = TriageEngine(config, aws_manager)
alert_dispatcher = EmergencyAlertDispatcher(config, aws_manager)

app = Flask(__name__, template_folder="templates")
app.secret_key = config.flask_secret_key


def _resolve_cors_origin(origin: str | None) -> str | None:
    if not origin:
        return None
    if "*" in config.cors_allowed_origins:
        return origin
    if origin in config.cors_allowed_origins:
        return origin
    return None


@app.before_request
def handle_cors_preflight():
    """Respond cleanly to browser CORS preflight OPTIONS requests."""
    if request.method == "OPTIONS" and request.path.startswith("/api/"):
        resp = make_response("", 204)
        allowed = _resolve_cors_origin(request.headers.get("Origin"))
        if allowed:
            resp.headers["Access-Control-Allow-Origin"] = allowed
            resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        return resp
    return None


@app.after_request
def apply_cors_headers(response):
    """Attach secure CORS headers for allowed Netlify and local origins."""
    allowed = _resolve_cors_origin(request.headers.get("Origin"))
    if allowed and request.path.startswith("/api/"):
        response.headers["Access-Control-Allow-Origin"] = allowed
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    return response


# ==============================================================================
# HTML Page Routes
# ==============================================================================

@app.route("/")
def index_page():
    """Main patient intake and AI symptom triage chatbot interface."""
    return render_template("index.html")


@app.route("/dashboard")
def dashboard_page():
    """Medical staff triage overview and emergency alerts dashboard."""
    return render_template("dashboard.html")


@app.route("/history")
def history_page():
    """Patient conversation history and symptom analysis records page."""
    return render_template("history.html")


# ==============================================================================
# REST API Endpoints
# ==============================================================================

@app.route("/api/health", methods=["GET"])
def api_health():
    """Return service readiness, verified AWS integration status, and storage mode."""
    status = aws_manager.status_summary(verify_live=True)
    storage_mode = "dynamodb" if status["dynamodb_verified"] else "local_fallback"
    data_store.last_storage_mode = storage_mode
    status["storage_mode"] = storage_mode
    status["tables"] = {
        "patients": config.patients_table,
        "analyses": config.analyses_table,
        "alerts": config.alerts_table,
        "history": config.history_table,
    }
    status["status"] = "healthy"
    status["timestamp"] = utc_now_iso()
    return jsonify(status), 200


@app.route("/api/patients", methods=["GET", "POST"])
def api_patients():
    """List registered patients or create/update a patient profile."""
    if request.method == "GET":
        return jsonify({"patients": data_store.list_patients(), "storage_mode": data_store.last_storage_mode}), 200

    payload = request.get_json(silent=True) or {}
    record, mode = data_store.save_patient(payload)
    return jsonify({"patient": record, "storage_mode": mode}), 201


@app.route("/api/patients/<patient_id>", methods=["GET"])
def api_get_patient(patient_id: str):
    """Retrieve a single patient profile by ID."""
    patient = data_store.get_patient(patient_id)
    if not patient:
        return jsonify({"error": f"Patient {patient_id} not found."}), 404
    return jsonify({"patient": patient, "storage_mode": data_store.last_storage_mode}), 200


@app.route("/api/chat", methods=["POST"])
def api_chat():
    """
    Process a patient symptom message through Lex V2, Bedrock/NLP triage,
    DynamoDB persistence, and automatic SNS + SMTP alerting on Critical cases.
    """
    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()
    if not message:
        return jsonify({"error": "Please enter a symptom description before submitting."}), 400

    session_id = (payload.get("session_id") or "").strip() or f"SES-{uuid.uuid4().hex[:10].upper()}"
    patient_info = payload.get("patient_info") or {}
    if payload.get("patient_id") and not patient_info.get("patient_id"):
        patient_info["patient_id"] = payload["patient_id"]

    patient_record, storage_mode = data_store.save_patient(patient_info)
    patient_id = patient_record["patient_id"]

    prior_history = data_store.get_session_history(session_id)

    # 1. Persist patient message
    user_ts = utc_now_iso()
    data_store.save_message(
        {
            "session_id": session_id,
            "timestamp": user_ts,
            "message_id": f"MSG-{uuid.uuid4().hex[:8].upper()}",
            "patient_id": patient_id,
            "patient_name": patient_record["full_name"],
            "sender": "patient",
            "message": message,
            "severity": None,
            "ai_source": None,
        }
    )

    # 2. Run triage analysis (Lex V2 + Bedrock + deterministic NLP safety fallback)
    triage = triage_engine.analyze(message, session_id, patient_record, prior_history)

    analysis_id = f"ANL-{uuid.uuid4().hex[:8].upper()}"
    analysis_record = {
        "analysis_id": analysis_id,
        "patient_id": patient_id,
        "patient_name": patient_record["full_name"],
        "session_id": session_id,
        "raw_message": message,
        "identified_symptoms": triage["identified_symptoms"],
        "severity": triage["severity"],
        "confidence_score": triage["confidence_score"],
        "triage_summary": triage["triage_summary"],
        "health_guidance": triage["health_guidance"],
        "red_flags": triage["red_flags"],
        "recommended_action": triage["recommended_action"],
        "ai_source": triage["ai_source"],
        "lex_intent": triage.get("lex_intent"),
        "timestamp": utc_now_iso(),
    }
    storage_mode = data_store.save_analysis(analysis_record)

    # 3. Trigger automatic emergency alert on Critical severity
    alert_record = None
    if triage["severity"] == "Critical":
        alert_record = alert_dispatcher.dispatch(patient_record, analysis_record, session_id)
        data_store.save_alert(alert_record)

    # 4. Persist assistant response in conversation history
    assistant_ts = utc_now_iso()
    if assistant_ts <= user_ts:
        assistant_dt = datetime.fromisoformat(user_ts) + timedelta(microseconds=10)
        assistant_ts = assistant_dt.isoformat()
    data_store.save_message(
        {
            "session_id": session_id,
            "timestamp": assistant_ts,
            "message_id": f"MSG-{uuid.uuid4().hex[:8].upper()}",
            "patient_id": patient_id,
            "patient_name": patient_record["full_name"],
            "sender": "assistant",
            "message": triage["triage_summary"],
            "severity": triage["severity"],
            "ai_source": triage["ai_source"],
            "metadata": {
                "analysis_id": analysis_id,
                "confidence_score": triage["confidence_score"],
                "identified_symptoms": triage["identified_symptoms"],
                "health_guidance": triage["health_guidance"],
                "red_flags": triage["red_flags"],
                "recommended_action": triage["recommended_action"],
                "alert_id": alert_record["alert_id"] if alert_record else None,
            },
        }
    )

    return jsonify(
        {
            "session_id": session_id,
            "patient": patient_record,
            "analysis": analysis_record,
            "alert_triggered": alert_record is not None,
            "alert": alert_record,
            "storage_mode": storage_mode,
        }
    ), 200


@app.route("/api/history/<session_id>", methods=["GET"])
def api_session_history(session_id: str):
    """Retrieve chronological conversation history for a single session."""
    messages = data_store.get_session_history(session_id)
    return jsonify({"session_id": session_id, "messages": messages, "storage_mode": data_store.last_storage_mode}), 200


@app.route("/api/history", methods=["GET"])
def api_all_history():
    """Retrieve all conversation sessions and symptom analyses for review."""
    messages = data_store.list_all_history()
    analyses = data_store.list_analyses()
    patients = data_store.list_patients()
    return jsonify(
        {
            "messages": messages,
            "analyses": analyses,
            "patients": patients,
            "storage_mode": data_store.last_storage_mode,
        }
    ), 200


@app.route("/api/dashboard", methods=["GET"])
def api_dashboard():
    """Aggregate clinical triage metrics, severity breakdown, and alerts."""
    analyses = data_store.list_analyses()
    alerts = data_store.list_alerts()
    patients = data_store.list_patients()

    severity_counts = {level: 0 for level in SEVERITY_LEVELS}
    for item in analyses:
        sev = item.get("severity")
        if sev in severity_counts:
            severity_counts[sev] += 1

    unacknowledged_alerts = sum(1 for a in alerts if not a.get("acknowledged", False))

    return jsonify(
        {
            "summary": {
                "total_patients": len(patients),
                "total_assessments": len(analyses),
                "total_alerts": len(alerts),
                "unacknowledged_alerts": unacknowledged_alerts,
                "severity_counts": severity_counts,
            },
            "recent_analyses": analyses[:25],
            "alerts": alerts[:25],
            "patients": patients[:25],
            "services": aws_manager.status_summary(),
            "storage_mode": data_store.last_storage_mode,
        }
    ), 200


@app.route("/api/alerts", methods=["GET", "POST"])
def api_alerts():
    """List emergency alerts or dispatch a manual emergency alert via SNS & SMTP."""
    if request.method == "GET":
        return jsonify({"alerts": data_store.list_alerts(), "storage_mode": data_store.last_storage_mode}), 200

    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()
    if not message:
        return jsonify({"error": "Please enter an emergency alert message."}), 400

    session_id = (payload.get("session_id") or "").strip() or f"SES-{uuid.uuid4().hex[:10].upper()}"
    patient_info = payload.get("patient_info") or {}
    if payload.get("patient_id") and not patient_info.get("patient_id"):
        patient_info["patient_id"] = payload["patient_id"]

    patient_record, _ = data_store.save_patient(patient_info)
    pseudo_analysis = {
        "analysis_id": f"MAN-{uuid.uuid4().hex[:8].upper()}",
        "severity": "Critical",
        "identified_symptoms": ["Manual Emergency Alert"],
        "triage_summary": message,
        "red_flags": ["Direct emergency alert raised by patient/staff"],
        "recommended_action": "Contact emergency services (112 / 911) and notify on-call clinical staff immediately.",
    }
    alert_record = alert_dispatcher.dispatch(patient_record, pseudo_analysis, session_id)
    storage_mode = data_store.save_alert(alert_record)
    return jsonify({"alert": alert_record, "patient": patient_record, "storage_mode": storage_mode}), 201


@app.route("/api/alerts/<alert_id>/acknowledge", methods=["POST"])
def api_acknowledge_alert(alert_id: str):
    """Mark an emergency alert as acknowledged by medical staff."""
    updated = data_store.acknowledge_alert(alert_id)
    if not updated:
        return jsonify({"error": f"Alert {alert_id} not found."}), 404
    return jsonify({"status": "acknowledged", "alert_id": alert_id}), 200


@app.route("/api/records/clear", methods=["POST"])
def api_clear_local_records():
    """Clear local fallback records during development without deleting DynamoDB data."""
    if data_store.last_storage_mode == "dynamodb":
        return jsonify(
            {
                "cleared": False,
                "message": "Protected mode: DynamoDB records cannot be bulk-deleted from the UI.",
                "storage_mode": "dynamodb",
            }
        ), 200
    data_store.clear_local_fallback()
    return jsonify(
        {
            "cleared": True,
            "message": "Local fallback session records cleared.",
            "storage_mode": "local_fallback",
        }
    ), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=config.port, debug=config.flask_debug)
