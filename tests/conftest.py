import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Blank (not unset) so load_dotenv cannot fill them in from a developer's real .env:
# the suite must never reach a live service.
for _name in (
    "SUPABASE_URL",
    "SUPABASE_KEY",
    "PINECONE_API_KEY",
    "GROQ_API_KEY",
    "HUGGING_FACE_API_KEY",
    "HF_TOKEN",
    "LANGSMITH_API_KEY",
    "ACCESS_TOKEN",
    "FEE_PERCENT",
    "FEE_FLAT_RUPEES",
    "FEE_TAX_PERCENT",
):
    os.environ[_name] = ""
os.environ["LANGSMITH_TRACING"] = "false"
