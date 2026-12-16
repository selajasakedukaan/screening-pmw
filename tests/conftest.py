import os
import tempfile

# Data uji dipisah dari data asli
os.environ["PMW_DATA_DIR"] = tempfile.mkdtemp(prefix="pmw_test_")
os.environ["PMW_ENGINE"] = "heuristic"
os.environ["ANTHROPIC_API_KEY"] = ""
