"""How inference_proxy/app.py starts as a program."""
import os
import runpy
import sys
import unittest
from unittest.mock import patch

PROXY_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
# Add inference_proxy to python path for testing
sys.path.insert(0, PROXY_DIR)


class TestApp(unittest.TestCase):
    """The __main__ block of the proxy."""

    def test_run_as_main(self):
        """Started as a program, the proxy runs without debug mode, debugger or reloader, with its routes."""
        with patch("flask.Flask.run") as mock_run:
            namespace = runpy.run_path(os.path.join(PROXY_DIR, "app.py"), run_name="__main__")

        mock_run.assert_called_once_with(debug=False, use_reloader=False, host='0.0.0.0', port=5001)
        rules = {rule.rule for rule in namespace["app"].url_map.iter_rules()}
        self.assertIn("/api/models/v1/chat/completions", rules)
        self.assertIn("/api/models/v1/embeddings", rules)
        self.assertIn("/api/models/load", rules)
