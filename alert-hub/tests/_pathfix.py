"""測試用：把 alert-hub/ 目錄加進 sys.path，讓 `import alert_hub` 可用，
不需要先 `pip install -e .`。"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
