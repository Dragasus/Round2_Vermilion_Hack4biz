import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("WCF_RUNTIME_DIR", "/tmp/wcf-test-runtime")
os.environ["WCF_LLM_PROVIDER"] = "offline"
