"""Application configuration for SQLMetrix Lite."""

import os

# Server
HOST = "0.0.0.0"
PORT = int(os.environ.get("SQLMETRIX_PORT", 8022))
DEBUG = os.environ.get("SQLMETRIX_DEBUG", "false").lower() == "true"

# Database -- application metadata (connections, history, etc.)
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_PATH = os.path.join(BASE_DIR, "instance", "sqlmetrix.db")
SQLALCHEMY_DATABASE_URI = os.environ.get(
    "DATABASE_URL", f"sqlite:///{DATABASE_PATH}"
)

# Sample target database (the DB users query against)
SAMPLE_DB_PATH = os.path.join(BASE_DIR, "instance", "sample_target.db")

# Application
APP_NAME = "SQLMetrix Lite"
APP_VERSION = "1.0.0"
APP_DESCRIPTION = "Natural Language to SQL query tool with Cloudflare AI"
SECRET_KEY = os.environ.get("SECRET_KEY", "sqlmetrix-dev-key-change-in-prod")
TESTING = False

# Query engine
MAX_RESULT_ROWS = 100
ALLOWED_STATEMENT_TYPES = ["SELECT"]
DANGEROUS_KEYWORDS = [
    "DROP", "DELETE", "INSERT", "UPDATE", "ALTER", "CREATE",
    "TRUNCATE", "EXEC", "EXECUTE", "GRANT", "REVOKE",
    "REPLACE", "MERGE", "CALL", "SHUTDOWN",
]

# Cloudflare Workers AI -- 3-account rotation for rate-limit avoidance
# Each account entry: {"account_id": "...", "api_token": "..."}
# Read from env vars with hardcoded fallbacks
CLOUDFLARE_ACCOUNTS = [
    {
        "account_id": os.environ.get(
            "CF_ACCOUNT_ID_1",
            "89fe2ef7ee9ec56f6ac8a65d8cf9399f",
        ),
        "api_token": os.environ.get(
            "CF_API_TOKEN_1",
            "jgSbIRso_zzSi4aqFhFMov9cFBbDR1Q1mhzeP-Fl",
        ),
    },
    {
        "account_id": os.environ.get(
            "CF_ACCOUNT_ID_2",
            "5806bee1d24c9ebeefc9455e7fea78e6",
        ),
        "api_token": os.environ.get(
            "CF_API_TOKEN_2",
            "cfat_knK3aBRpZzvddl8Xn2bjExBITz0WgFm4u4nTpyGb07e6f098",
        ),
    },
    {
        "account_id": os.environ.get(
            "CF_ACCOUNT_ID_3",
            "f58f1295cbb64685eb7e7dea512ab8ce",
        ),
        "api_token": os.environ.get(
            "CF_API_TOKEN_3",
            "cfat_dJupZtjtKuhoxWiFcggtUFmnr82yMOb52c7wyEyw901c696d",
        ),
    },
]

CLOUDFLARE_MODEL = os.environ.get(
    "CF_MODEL", "@cf/meta/llama-3.1-8b-instruct"
)
CLOUDFLARE_TIMEOUT = int(os.environ.get("CF_TIMEOUT", "30"))
