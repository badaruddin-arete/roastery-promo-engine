"""Unit tests for roastery_rule_engine. Run: python -m unittest discover -s tests -v"""

import csv
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import roastery_rule_engine as engine

DATASET_PATH = PROJECT_ROOT / "data" / "raw_orders_roastery.csv"


def make_order(order_id="T-001", customer_type="Kafe", weight_kg=10.0, zone=0,
               is_same_day=False, input_sequence=0):
    """Build an Order with test defaults."""
    return engine.Order(
        order_id=order_id,
        customer_name="Test Customer",
        customer_type=customer_type,
        weight_kg=weight_kg,
        zone=zone,
        is_same_day=is_same_day,
        input_sequence=input_sequence,
    )


def price(order):
    """Apply pricing rules and return the same order."""
    engine.evaluate_pricing_rules(order, engine.SHIPPING_MATRIX)
    return order


class ShippingMatrixTest(unittest.TestCase):

    def test_matrix_is_3x3_and_matches_spec(self):
        self.assertEqual(engine.SHIPPING_MATRIX, [
            [15_000, 25_000, 40_000],
            [30_000, 55_000, 85_000],
            [60_000, 110_000, 175_000],
        ])

    def test_weight_category_boundaries(self):
        self.assertEqual(engine.get_weight_category(1), 0)
        self.assertEqual(engine.get_weight_category(5), 0)
        self.assertEqual(engine.get_weight_category(6), 1)
        self.assertEqual(engine.get_weight_category(20), 1)
        self.assertEqual(engine.get_weight_category(21), 2)


class PricingRulesTest(unittest.TestCase):

    def test_r1_kafe_bulk_near_zone_free_shipping(self):
        order = price(make_order(weight_kg=25, zone=0))
        self.assertEqual(order.rule_id, "R1")
        self.assertEqual(order.base_price, 3_000_000)
        self.assertEqual(order.discount_amount, 450_000)
        self.assertEqual(order.shipping_cost, 0)
        self.assertEqual(order.final_total, 2_550_000)

    def test_r1_applies_to_zone_1_at_20kg_boundary(self):
        order = price(make_order(weight_kg=20, zone=1))
        self.assertEqual(order.rule_id, "R1")
        self.assertEqual(order.shipping_cost, 0)

    def test_r2_kafe_bulk_out_of_province_half_subsidy(self):
        order = price(make_order(weight_kg=35, zone=2))
        self.assertEqual(order.rule_id, "R2")
        self.assertEqual(order.discount_amount, 630_000)
        self.assertEqual(order.shipping_cost, 87_500)
        self.assertEqual(order.final_total, 3_657_500)

    def test_r3_kafe_mid_volume_any_zone(self):
        order = price(make_order(weight_kg=19, zone=2))
        self.assertEqual(order.rule_id, "R3")
        self.assertEqual(order.discount_amount, 182_400)
        self.assertEqual(order.shipping_cost, 110_000)
        self.assertEqual(order.final_total, 2_207_600)

    def test_r3_lower_boundary_6kg(self):
        self.assertEqual(price(make_order(weight_kg=6)).rule_id, "R3")

    def test_r4_retail_local_free_shipping(self):
        order = price(make_order(customer_type="Retail", weight_kg=5, zone=0))
        self.assertEqual(order.rule_id, "R4")
        self.assertEqual(order.discount_amount, 30_000)
        self.assertEqual(order.shipping_cost, 0)
        self.assertEqual(order.final_total, 570_000)

    def test_r5_retail_remote_no_promo(self):
        order = price(make_order(customer_type="Retail", weight_kg=10, zone=2))
        self.assertEqual(order.rule_id, "R5")
        self.assertEqual(order.discount_amount, 0)
        self.assertEqual(order.shipping_cost, 110_000)
        self.assertEqual(order.final_total, 1_310_000)

    def test_r6_small_kafe_order(self):
        order = price(make_order(weight_kg=5, zone=1))
        self.assertEqual(order.rule_id, "R6")
        self.assertEqual(order.discount_amount, 0)
        self.assertEqual(order.final_total, 630_000)

    def test_r6_small_retail_order(self):
        order = price(make_order(customer_type="Retail", weight_kg=4.5, zone=0))
        self.assertEqual(order.rule_id, "R6")
        self.assertEqual(order.shipping_cost, 15_000)

    def test_no_free_shipping_outside_r1_and_r4(self):
        """Out-of-province bulk orders must never ship free."""
        order = price(make_order(weight_kg=50, zone=2))
        self.assertGreater(order.shipping_cost, 0)


class ValidationTest(unittest.TestCase):

    def load_quietly(self, path):
        """Load orders and return them with the captured log."""
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            orders = engine.load_and_validate_orders(path)
        return orders, buffer.getvalue()

    def test_dataset_has_25_rows_22_valid_3_skipped(self):
        with open(DATASET_PATH, newline="", encoding="utf-8") as csv_file:
            raw_rows = list(csv.DictReader(csv_file))
        orders, log = self.load_quietly(DATASET_PATH)
        self.assertEqual(len(raw_rows), 25)
        self.assertEqual(len(orders), 22)
        self.assertEqual(log.count("[WARN]"), 3)
        self.assertIn("weight_kg -5", log)
        self.assertIn("zone 9", log)
        self.assertIn("customer_type <empty>", log)

    def test_dataset_covers_every_rule(self):
        orders, _ = self.load_quietly(DATASET_PATH)
        rule_counts = {}
        for order in orders:
            price(order)
            rule_counts[order.rule_id] = rule_counts.get(order.rule_id, 0) + 1
        self.assertEqual(sorted(rule_counts), ["R1", "R2", "R3", "R4", "R5", "R6"])
        self.assertGreaterEqual(min(rule_counts.values()), 3)

    def test_rejects_bad_rows_and_reads_excel_bom(self):
        content = (
            "\ufefforder_id,customer_name,customer_type,weight_kg,zone,is_same_day\n"
            "A-1,Kopi A,Kafe,10,0,1\n"
            "a-1,Kopi B,Kafe,10,0,1\n"
            "A-2,Kopi C,Kafe,abc,0,1\n"
            "A-3,Kopi D,Kafe,10,0,maybe\n"
            "A-4,Kopi E,Kafe,nan,0,1\n"
            "A-5,Kopi F,Kafe,inf,0,1\n"
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "orders.csv"
            path.write_bytes(content.encode("utf-8"))
            orders, log = self.load_quietly(path)
        self.assertEqual([o.order_id for o in orders], ["A-1"])
        self.assertEqual(log.count("[WARN]"), 5)
        self.assertIn("duplicate order_id", log)
        self.assertEqual(log.count("not a finite number"), 2)

    def test_missing_column_raises(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "orders.csv"
            path.write_text("order_id,customer_name\nA-1,Kopi A\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                self.load_quietly(path)


class PriorityAndQuotaTest(unittest.TestCase):

    def test_priority_formula(self):
        order = make_order(customer_type="Kafe", weight_kg=12, is_same_day=True)
        self.assertEqual(engine.compute_priority_score(order), 162)
        retail = make_order(customer_type="Retail", weight_kg=7, is_same_day=False)
        self.assertEqual(engine.compute_priority_score(retail), 7)

    def test_sort_is_descending_and_stable(self):
        orders = [
            make_order("A", "Retail", 20, input_sequence=0),
            make_order("B", "Retail", 50, input_sequence=1),
            make_order("C", "Retail", 20, input_sequence=2),
        ]
        engine.calculate_priority_and_quota(orders, daily_limit_kg=1000)
        self.assertEqual([o.order_id for o in orders], ["B", "A", "C"])

    def test_quota_never_exceeds_limit_and_uses_first_fit(self):
        orders = [
            make_order("HEAVY", "Kafe", 100, is_same_day=True, input_sequence=0),
            make_order("BIG", "Kafe", 60, input_sequence=1),
            make_order("SMALL", "Retail", 40, input_sequence=2),
        ]
        engine.calculate_priority_and_quota(orders, daily_limit_kg=150)
        status = {o.order_id: o.dispatch_status for o in orders}
        self.assertEqual(status["HEAVY"], engine.STATUS_DISPATCH)
        self.assertEqual(status["BIG"], engine.STATUS_BACKLOG)
        self.assertEqual(status["SMALL"], engine.STATUS_DISPATCH)

    def test_exact_150kg_fits(self):
        orders = [make_order("A", weight_kg=100), make_order("B", weight_kg=50, input_sequence=1)]
        engine.calculate_priority_and_quota(orders, daily_limit_kg=150)
        self.assertTrue(all(o.dispatch_status == engine.STATUS_DISPATCH for o in orders))
        decimal_orders = [
            make_order("C", weight_kg=149.9, is_same_day=True),
            make_order("D", "Retail", 0.1, input_sequence=1),
        ]
        engine.calculate_priority_and_quota(decimal_orders, daily_limit_kg=150)
        self.assertTrue(all(o.dispatch_status == engine.STATUS_DISPATCH for o in decimal_orders))

    def test_full_dataset_quota(self):
        with redirect_stdout(io.StringIO()):
            orders = engine.load_and_validate_orders(DATASET_PATH)
        for order in orders:
            price(order)
        engine.calculate_priority_and_quota(orders, daily_limit_kg=150)
        dispatched = [o for o in orders if o.dispatch_status == engine.STATUS_DISPATCH]
        dispatched_kg = sum(o.weight_kg for o in dispatched)
        self.assertLessEqual(dispatched_kg, 150)
        self.assertEqual(dispatched_kg, 150)
        self.assertEqual(len(dispatched), 12)
        scores = [o.priority_score for o in orders]
        self.assertEqual(scores, sorted(scores, reverse=True))


class ExportAndSearchTest(unittest.TestCase):

    def test_export_writes_ranked_rows(self):
        orders = [price(make_order("B-2", weight_kg=8)), price(make_order("B-1", weight_kg=30))]
        engine.calculate_priority_and_quota(orders)
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = engine.export_dispatch_schedule(orders, Path(tmp_dir) / "out" / "s.csv")
            with open(path, newline="", encoding="utf-8") as csv_file:
                rows = list(csv.DictReader(csv_file))
        self.assertEqual([r["order_id"] for r in rows], ["B-1", "B-2"])
        self.assertEqual(rows[0]["dispatch_rank"], "1")
        self.assertEqual(rows[0]["rule_id"], "R1")

    def test_binary_search_hits_and_misses(self):
        orders = [make_order(f"KNR-{n:03d}") for n in (7, 2, 9, 4)]
        index = engine.build_search_index(orders)
        self.assertEqual([o.order_id for o in index],
                         ["KNR-002", "KNR-004", "KNR-007", "KNR-009"])
        self.assertEqual(engine.binary_search_order(index, "KNR-009").order_id, "KNR-009")
        self.assertIsNone(engine.binary_search_order(index, "KNR-005"))


if __name__ == "__main__":
    unittest.main()
