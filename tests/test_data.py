"""대상 읽기 — JSON/CSV 정규화와 스펙 파싱."""

import json
import tempfile
import unittest
from pathlib import Path

from lint.data import LintSpec, as_ref_list, is_date_valid, load_dataset, parse_number, parse_quantity, truthy


class TestLoadDataset(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_json_with_spec(self):
        path = self.tmp / "d.json"
        path.write_text(
            json.dumps(
                {
                    "rows": [{"id": "a", "n": 1}],
                    "totals": {"n": 1},
                    "lint": {"required": ["id"], "sum_columns": ["n"]},
                }
            ),
            encoding="utf-8",
        )
        ds = load_dataset(path)
        self.assertEqual(ds.rows[0]["id"], "a")
        self.assertEqual(ds.totals["n"], 1)
        self.assertEqual(ds.spec.required, ("id",))
        self.assertEqual(ds.spec.sum_columns, ("n",))

    def test_json_rows_list(self):
        path = self.tmp / "rows.json"
        path.write_text(json.dumps([{"id": 1, "b": 2}]), encoding="utf-8")
        ds = load_dataset(path)
        self.assertEqual(ds.columns, ["id", "b"])
        self.assertEqual(len(ds.rows), 1)

    def test_csv(self):
        path = self.tmp / "d.csv"
        path.write_text("id,amount\n1,1000\n2,2000\n", encoding="utf-8")
        ds = load_dataset(path)
        self.assertEqual(ds.columns, ["id", "amount"])
        self.assertEqual(ds.rows[1]["amount"], "2000")

    def test_external_spec_overrides_embedded(self):
        path = self.tmp / "d.json"
        path.write_text(
            json.dumps({"rows": [{"id": 1}], "lint": {"required": ["id"], "tolerance": 0.5}}),
            encoding="utf-8",
        )
        ds = load_dataset(path, {"tolerance": 0.01})
        self.assertEqual(ds.spec.tolerance, 0.01)
        self.assertEqual(ds.spec.required, ("id",))


class TestSpec(unittest.TestCase):
    def test_unknown_key_is_an_error_not_silently_ignored(self):
        with self.assertRaises(ValueError) as ctx:
            LintSpec.from_dict({"sum_colums": ["a"]})
        self.assertIn("sum_colums", str(ctx.exception))

    def test_units_and_tuples(self):
        spec = LintSpec.from_dict(
            {"units": {"p": {"allow": ["원"], "canonical": "원", "scale": {"만원": 10000}}}, "unique": [["a", "b"]]}
        )
        self.assertEqual(spec.units["p"].allow, ("원",))
        self.assertEqual(spec.units["p"].scale["만원"], 10000)
        self.assertEqual(spec.unique, (("a", "b"),))


class TestParsing(unittest.TestCase):
    def test_parse_number(self):
        self.assertEqual(parse_number("1,200"), 1200)
        self.assertEqual(parse_number(" 3.5 "), 3.5)
        self.assertEqual(parse_number(7), 7)
        self.assertIsNone(parse_number(""))
        self.assertIsNone(parse_number("abc"))

    def test_parse_quantity(self):
        self.assertEqual(parse_quantity("1,200원"), (1200.0, "원"))
        self.assertEqual(parse_quantity({"value": 2, "unit": "만원"}), (2.0, "만원"))
        self.assertEqual(parse_quantity(3), (3.0, ""))

    def test_is_date_valid(self):
        self.assertTrue(is_date_valid("2026-12-09", "iso"))
        self.assertFalse(is_date_valid("2026-02-30", "iso"))
        self.assertFalse(is_date_valid("2026/12/09", "iso"))
        self.assertTrue(is_date_valid("2026.12.09.", "kr"))
        self.assertTrue(is_date_valid("20261209", "compact"))
        with self.assertRaises(ValueError):
            is_date_valid("2026-12-09", "rfc9999")

    def test_refs_and_truthy(self):
        self.assertEqual(as_ref_list("g1, g2;g3"), ["g1", "g2", "g3"])
        self.assertEqual(as_ref_list(["g1", " "]), ["g1"])
        self.assertEqual(as_ref_list(None), [])
        self.assertTrue(truthy("정답"))
        self.assertTrue(truthy(1))
        self.assertFalse(truthy("0"))


if __name__ == "__main__":
    unittest.main()
