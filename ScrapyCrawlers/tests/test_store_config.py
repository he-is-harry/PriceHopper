import os
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
if str(SCRAPY_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRAPY_ROOT))

from ScrapyCrawlers import store_config


class StoreConfigTest(unittest.TestCase):
    def test_env_var_wins_and_postal_is_normalized(self):
        with mock.patch.dict(os.environ, {"WALMART_POSTAL_CODE": "a1a 1a1"}):
            self.assertEqual(store_config.walmart_postal_code(), "A1A1A1")

    def test_missing_setting_is_empty(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            # .env file may exist locally; the point is env vars are
            # consulted first and a missing key yields "".
            with mock.patch.object(store_config, "_load_env_file", return_value={}):
                self.assertEqual(store_config.walmart_store_id(), "")


if __name__ == "__main__":
    unittest.main()
