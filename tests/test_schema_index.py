"""Foreign-key validation retains its two-pass checks and fresh column identities."""
import copy
import unittest

from test_erd import schema
import erd
from vrecord import RecordError


class SchemaReferences(unittest.TestCase):
    def assert_problem(self, value, expected):
        with self.assertRaises(RecordError) as caught:
            erd.validate(value)
        self.assertEqual(str(caught.exception), expected)

    def test_forward_self_and_composite_references_keep_the_input_unchanged(self):
        value = schema(True)
        customers, orders, items = value["tables"]
        customers["columns"].append({"name": "parent_id", "type": "bigint"})
        customers["foreign_keys"] = [
            {"columns": ["parent_id"], "references": {"table": "customers", "columns": ["id"]}}]
        orders["foreign_keys"].append(
            {"columns": ["customer_id", "id"],
             "references": {"table": "customers", "columns": ["id", "parent_id"]}})
        # Every non-self reference points to a later table, including a composite key.
        value["tables"] = [items, orders, customers]
        original = copy.deepcopy(value)
        self.assertIs(erd.validate(value), value)
        self.assertEqual(value, original)

    def test_unknown_table_and_target_column_keep_their_messages(self):
        for target, column, expected in (
                ("missing", "id", "orders: references unknown table missing"),
                ("customers", "amount", "orders: references an unknown column of customers")):
            with self.subTest(target=target, column=column):
                value = schema(False)
                value["tables"][1]["foreign_keys"][0]["references"] = {
                    "table": target, "columns": [column]}
                # 'amount' exists in orders, but may not stand in for a customers column.
                self.assert_problem(value, expected)

    def test_duplicate_target_columns_are_rejected_before_reference_errors(self):
        value = schema(False)
        customers, orders, _ = value["tables"]
        value["tables"] = [orders, customers]
        orders["foreign_keys"][0]["references"]["table"] = "missing"
        customers["columns"].append(copy.deepcopy(customers["columns"][0]))
        self.assert_problem(value, "customers: duplicate column id")

    def test_duplicate_tables_are_not_overwritten_by_the_reference_lookup(self):
        value = schema(False)
        value["tables"][1]["foreign_keys"][0]["references"]["table"] = "missing"
        value["tables"].append(copy.deepcopy(value["tables"][0]))
        self.assert_problem(value, "schema: duplicate table customers")

    def test_reference_errors_follow_table_and_foreign_key_order(self):
        value = schema(True)
        orders, items = value["tables"][1:]
        orders["foreign_keys"][0]["references"]["columns"] = ["missing"]
        orders["foreign_keys"].append(
            {"columns": ["id"], "references": {"table": "absent", "columns": ["id"]}})
        items["foreign_keys"][0]["references"]["table"] = "unknown"
        self.assert_problem(value, "orders: references an unknown column of customers")
        orders["foreign_keys"][0]["references"]["columns"] = ["id"]
        self.assert_problem(value, "orders: references unknown table absent")
        orders["foreign_keys"].pop()
        self.assert_problem(value, "order_items: references unknown table unknown")

    def test_validation_rebuilds_columns_after_the_schema_changes(self):
        value = schema(False)
        erd.validate(value)
        value["tables"][0]["columns"][0]["name"] = "replacement_id"
        self.assert_problem(value, "orders: references an unknown column of customers")
        value["tables"][1]["foreign_keys"][0]["references"]["columns"] = ["replacement_id"]
        self.assertIs(erd.validate(value), value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
