"""Settings, read from environment variables (or a .env file next to the project)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """Tiny .env loader so the project needs no extra dependency for it."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

APP_NAME = os.getenv("APP_NAME", "Breadcrumb")

# OpenAI: leave the key empty to run with the built-in fallbacks.
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
OPENAI_TRANSCRIBE_MODEL = os.getenv("OPENAI_TRANSCRIBE_MODEL", "gpt-transcribe")

# Twilio: only needed to download WhatsApp voice notes and to check request signatures.
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_VALIDATE = os.getenv("TWILIO_VALIDATE", "0") == "1"
# Sender for proactive alerts. The default is Twilio's shared WhatsApp sandbox number.
TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
TWILIO_SMS_FROM = os.getenv("TWILIO_SMS_FROM", "")
# Shown on the dashboard as a QR code so anyone can join your sandbox and try it on their phone.
TWILIO_SANDBOX_NUMBER = os.getenv("TWILIO_SANDBOX_NUMBER", "+14155238886")
TWILIO_SANDBOX_JOIN = os.getenv("TWILIO_SANDBOX_JOIN", "")  # e.g. "join apple-river" from the Twilio Console
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")

# Demo mode: a real phone's location pin is usually outside the fictional neighborhood. If a pin is
# farther than this from every site, the bot uses Main St library instead and says so. 0 turns it off.
DEMO_SNAP_MILES = float(os.getenv("DEMO_SNAP_MILES", "1"))

# How long the bot remembers a conversation (place, language, where it sent them) for follow-ups and alerts.
SESSION_MINUTES = int(os.getenv("SESSION_MINUTES", "120"))

# How long a staff confirmation of "food available" stays valid.
FRESH_MINUTES = int(os.getenv("FRESH_MINUTES", "120"))

# Demo-only secret used to derive each site device's signing key.
DEVICE_SECRET = os.getenv("DEVICE_SECRET", "hackathon-demo-secret")

# Simulated radio airtime, in seconds per hop (slowed a little so people can watch it).
RADIO_DELAY = float(os.getenv("RADIO_DELAY", "1.2"))

DB_PATH = os.getenv("DB_PATH", str(ROOT / "breadcrumb.db"))
REQUEST_RETENTION_DAYS = int(os.getenv("REQUEST_RETENTION_DAYS", "30"))
