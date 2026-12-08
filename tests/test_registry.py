"""규칙 표 — 카탈로그의 ID·등급이 코드에 그대로 살아 있는지 확인한다."""

import re
import unittest

from lint.registry import (
    CATALOG_RULE_COUNT,
    IMPLEMENTED_RULE_COUNT,
    RULES,
    describe_table,
    rules_by_layer,
    select,
)
from lint.rules_l0 import RULE_CHECKS as L0_CHECKS
from lint.rules_l1 import RULE_CHECKS as L1_CHECKS
from lint.rules_l2 import RULE_CHECKS as L2_CHECKS
from lint.models import Severity

#: 패턴 02 §4 카탈로그의 기본 등급. 문서를 고치면 여기도 같이 고친다.
CATALOG_SEVERITY = {
    "LINT-L0-01": Severity.BLOCK,
    "LINT-L0-02": Severity.BLOCK,
    "LINT-L0-03": Severity.BLOCK,
    "LINT-L0-04": Severity.BLOCK,
    "LINT-L0-05": Severity.BLOCK,
    "LINT-L0-06": Severity.BLOCK,
    "LINT-L1-01": Severity.BLOCK,
    "LINT-L1-02": Severity.BLOCK,
    "LINT-L1-03": Severity.BLOCK,
    "LINT-L1-04": Severity.BLOCK,
    "LINT-L1-05": Severity.BLOCK,
    "LINT-L1-06": Severity.WARN,
    "LINT-L1-07": Severity.BLOCK,
    "LINT-L2-01": Severity.BLOCK,
    "LINT-L2-02": Severity.BLOCK,
    "LINT-L2-03": Severity.BLOCK,
    "LINT-L2-04": Severity.BLOCK,
    "LINT-L2-05": Severity.WARN,
    "LINT-L2-06": Severity.WARN,
    "LINT-L2-07": Severity.WARN,
    "LINT-L2-08": Severity.WARN,
    "LINT-L2-09": Severity.BLOCK,
}


class TestCatalog(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(CATALOG_RULE_COUNT, 22)
        self.assertEqual(IMPLEMENTED_RULE_COUNT, 24)
        self.assertEqual(len(RULES), 24)

    def test_ids_well_formed_and_contiguous(self):
        for layer in ("L0", "L1", "L2"):
            rules = rules_by_layer(layer)
            numbers = [rule.number for rule in rules]
            self.assertEqual(numbers, list(range(1, len(rules) + 1)), layer)
            for rule in rules:
                self.assertRegex(rule.rule_id, rf"^LINT-{layer}-\d{{2}}$")

    def test_every_rule_has_an_implementation(self):
        checks = {"L0": L0_CHECKS, "L1": L1_CHECKS, "L2": L2_CHECKS}
        for rule in RULES.values():
            self.assertIn(rule.rule_id, checks[rule.layer], rule.rule_id)

    def test_implementations_are_registered_rules(self):
        for rule_id in list(L0_CHECKS) + list(L1_CHECKS) + list(L2_CHECKS):
            self.assertIn(rule_id, RULES)

    def test_catalog_severities_match_document(self):
        for rule_id, severity in CATALOG_SEVERITY.items():
            self.assertIs(RULES[rule_id].severity, severity, rule_id)

    def test_extensions_are_marked(self):
        extensions = sorted(rule.rule_id for rule in RULES.values() if rule.extension)
        self.assertEqual(extensions, ["LINT-L1-08", "LINT-L2-10"])

    def test_every_rule_has_title_method_and_doc(self):
        for rule in RULES.values():
            self.assertTrue(rule.title)
            self.assertTrue(rule.method)
            self.assertTrue(rule.doc)


class TestSelection(unittest.TestCase):
    def test_select_by_layer(self):
        ids = [rule.rule_id for rule in select(layers=["L1"])]
        self.assertEqual(len(ids), 8)
        self.assertTrue(all(rule_id.startswith("LINT-L1") for rule_id in ids))

    def test_select_by_rule_id(self):
        ids = [rule.rule_id for rule in select(only=["LINT-L2-03"])]
        self.assertEqual(ids, ["LINT-L2-03"])

    def test_select_accepts_layer_token_in_only(self):
        ids = [rule.rule_id for rule in select(only=["L0"])]
        self.assertTrue(all(rule_id.startswith("LINT-L0") for rule_id in ids))

    def test_skip_rule_and_layer(self):
        ids = [rule.rule_id for rule in select(skip=["LINT-L1-06", "L2"])]
        self.assertNotIn("LINT-L1-06", ids)
        self.assertFalse(any(rule_id.startswith("LINT-L2") for rule_id in ids))

    def test_describe_table_lists_all(self):
        table = describe_table()
        for rule_id in RULES:
            self.assertIn(rule_id, table)
        self.assertIn("확장", table)


if __name__ == "__main__":
    unittest.main()
