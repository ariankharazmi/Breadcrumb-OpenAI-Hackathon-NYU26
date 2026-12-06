import os
import tempfile

# Set before any app module reads its config.
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ["RADIO_DELAY"] = "0.05"
os.environ["OPENAI_API_KEY"] = ""
