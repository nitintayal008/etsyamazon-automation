import json
import tempfile
import unittest
from pathlib import Path

import automate_gemini
import config
import db
import generate_listing


class BatchSelectionTest(unittest.TestCase):
    def test_get_batch_product_dirs_only_current_batch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            data_dir.mkdir()
            for name in ["old-1", "current-1", "current-2"]:
                (data_dir / name).mkdir()

            original_data_dir = config.DATA_DIR
            original_batch = config.BATCH
            original_db_path = db.DB_PATH
            try:
                config.DATA_DIR = data_dir
                config.BATCH = "batch-2"
                db.DB_PATH = Path(tmpdir) / "pipeline.db"

                db.init()
                db.upsert("old-1", batch="batch-1")
                db.upsert("current-1", batch="batch-2")
                db.upsert("current-2", batch="batch-2")

                dirs = automate_gemini.get_batch_product_dirs(data_dir, "batch-2")
                self.assertEqual([d.name for d in dirs], ["current-1", "current-2"])
            finally:
                config.DATA_DIR = original_data_dir
                config.BATCH = original_batch
                db.DB_PATH = original_db_path

    def test_build_product_context_prompt_includes_title_and_description(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            product_dir = Path(tmpdir) / "demo-product"
            product_dir.mkdir()
            product = {
                "title": "Krishna Idol Statue for Temple Decoration",
                "about_this_item": [
                    "Gold plated idol for pooja room and home temple.",
                    "Ideal for festive and devotional gifting."
                ],
                "all_details": {
                    "Theme": "Religious",
                    "Material": "Metal",
                    "Colour": "Gold"
                }
            }
            (product_dir / "product.json").write_text(json.dumps(product), encoding="utf-8")

            prompt = automate_gemini.build_product_context_prompt(product_dir)

            self.assertIn("Krishna Idol Statue for Temple Decoration", prompt)
            self.assertIn("Gold plated idol for pooja room and home temple", prompt)
            self.assertIn("PRODUCT CONTEXT TO FOLLOW", prompt)
            self.assertIn("Theme: Religious", prompt)

    def test_try_parse_accepts_fenced_json_with_nested_description(self):
        raw = '''Here is the listing:
```json
{"title":"Silver necklace", "description":"Use {this} carefully.", "tags":["silver necklace"]}
```
'''
        data = generate_listing._try_parse(raw)
        self.assertEqual(data["title"], "Silver necklace")
        self.assertEqual(data["description"], "Use {this} carefully.")

    def test_try_parse_rejects_unrelated_json(self):
        self.assertIsNone(generate_listing._try_parse('{"status":"done"}'))
