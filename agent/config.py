
import os

from dotenv import load_dotenv

load_dotenv()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite")

# Search
TARGET_POSTINGS = 60
MIN_POSTINGS = 20
MAX_RETRIES = 2
MAX_TOOL_CALLS_PER_ROUND = 8
MAX_POSTINGS = 500
RESULTS_PER_PAGE = 50
MAX_EXTRA_PAGES = 4


MAX_CLARIFY_ROUNDS = 2

# Analysis
BATCH_SIZE = 100
DESCRIPTION_CHARS = 600


HIGH_CONFIDENCE_MIN = 30
MEDIUM_CONFIDENCE_MIN = 10


ADZUNA_COUNTRIES = {
    "at": "EUR", "au": "AUD", "be": "EUR", "br": "BRL", "ca": "CAD", "ch": "CHF",
    "de": "EUR", "es": "EUR", "fr": "EUR", "gb": "GBP", "in": "INR", "it": "EUR",
    "mx": "MXN", "nl": "EUR", "nz": "NZD", "pl": "PLN", "sg": "SGD", "us": "USD",
    "za": "ZAR",
}


FX_TO_USD = {
    "USD": 1.0, "EUR": 1.08, "GBP": 1.27, "INR": 0.012, "AUD": 0.66, "CAD": 0.73,
    "CHF": 1.13, "BRL": 0.18, "MXN": 0.055, "NZD": 0.60, "PLN": 0.25, "SGD": 0.74,
    "ZAR": 0.055,
}
