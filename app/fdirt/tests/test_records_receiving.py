"""FR-001 to FR-023, and Test Case 1."""

import frappe
from frappe.utils import add_days, today

from fdirt.tests.base import FAR, GEO, LIN, NAM, Case, services, stock


class Records(Case):
	def test_fr001_006_duplicate_sku_is_refused_and_named(self):
		sku = self.item(name="Rice")
		with self.refused(sku, "already belongs to", "Rice", error=frappe.DuplicateEntryError):
			frappe.get_doc({"doctype": "Item", "item_code": sku, "item_name": "Other", "stock_uom": "Case"}).insert()

	def test_fr002_product_has_four_fields_and_is_found(self):
		sku = f"RICE-{self.n}"
		frappe.get_doc({"doctype": "Item", "item_code": sku, "item_name": f"Brown rice {self.n}", "stock_uom": "Bag", "fdirt_storage_notes": "Keep dry"}).insert()
		found = frappe.get_all("Item", filters={"item_name": ("like", f"%rice {self.n}%")}, fields=["item_code", "stock_uom", "fdirt_storage_notes"])
		self.assertEqual(found, [{"item_code": sku, "stock_uom": "Bag", "fdirt_storage_notes": "Keep dry"}])

	def test_missing_product_fields_are_named(self):
		with self.refused("Product name", "Unit of measure"):
			frappe.get_doc({"doctype": "Item", "item_code": f"X-{self.n}", "item_name": " ", "stock_uom": ""}).insert()

	def test_fr005_identifiers_do_not_change(self):
		self.assertRegex(self.supplier(), r"^SUP-\d+$")
		self.assertRegex(self.customer(), r"^CUST-\d+$")
		for doctype, name, field in (("Supplier", self.supplier(), "supplier_name"), ("Customer", self.customer(), "customer_name")):
			doc = frappe.get_doc(doctype, name)
			doc.set(field, "New name")
			doc.save()
			self.assertEqual(frappe.db.get_value(doctype, {field: "New name", "name": name}), name)
			with self.refused("never changes"):
				frappe.rename_doc(doctype, name, name + "-X", force=True)
		with self.refused("never changes"):
			frappe.rename_doc("Warehouse", GEO, "Elsewhere - GFD", force=True)

	def test_fr008_linked_records_are_kept_but_can_be_inactive(self):
		item, supplier = self.item(), self.supplier()
		batch = self.batch(item, supplier)
		for doctype, name in (("Item", item), ("Supplier", supplier)):
			with self.refused():
				frappe.delete_doc(doctype, name)
			doc = frappe.get_doc(doctype, name)
			doc.disabled = 1
			doc.save()
		with self.refused("inactive"):
			self.receive(item, supplier)
		self.assertEqual(self.at(batch)["on_hand"], 10)

	def test_fr007_009_only_managers_and_granted_editors_edit_records(self):
		item = self.item()
		for role in ("GFD Warehouse Staff", "GFD Order Staff", "GFD Recall Officer", "GFD Executive"):
			with self.as_role(role), self.refused(error=frappe.PermissionError):
				doc = frappe.get_doc("Item", item)
				doc.item_name = "Changed"
				doc.save()
			with self.as_role(role), self.refused(error=frappe.PermissionError):
				frappe.get_doc({"doctype": "Supplier", "supplier_name": "Mine"}).insert()
		for role in ("GFD Manager", "GFD Administrator", "GFD Record Editor"):
			with self.as_role(role):
				doc = frappe.get_doc("Item", item)
				doc.item_name = role
				doc.save()
				self.assertEqual(frappe.db.get_value("Item", item, "item_name"), role)
				frappe.get_doc({"doctype": "Supplier", "supplier_name": f"By {role} {self.n}"}).insert()


class Receiving(Case):
	def test_fr011_same_code_from_two_suppliers_is_two_batches(self):
		item = self.item()
		a, b = self.batch(item, self.supplier(), "PB-1"), self.batch(item, self.supplier(), "PB-1")
		self.assertNotEqual(a, b)

	def test_fr011_codes_differ_by_case_and_spaces(self):
		item, supplier = self.item(), self.supplier()
		self.assertEqual(len({self.batch(item, supplier, c) for c in ("ab1", "AB1", "AB1 ", "áb1")}), 4)

	def test_fr012_leading_zeros_are_kept(self):
		batch = self.batch(self.item(), code="00742")
		self.assertEqual(frappe.db.get_value("Batch", batch, "fdirt_supplier_batch_code"), "00742")

	def test_fr013_014_020_023_receipt_keeps_every_value(self):
		item, supplier = self.item(), self.supplier()
		with self.as_role("GFD Warehouse Staff", GEO) as user:
			r = self.receive(item, supplier, "K1", 8, expected_qty=10, delivery_reference="DEL-77", best_before="2030-06-30")
		self.assertIn("2 short is noted against DEL-77", r["message"])
		doc = frappe.get_doc("Purchase Receipt", r["name"])
		row = doc.items[0]
		self.assertEqual(
			(doc.supplier, row.item_code, row.batch_no, str(doc.posting_date), row.qty, row.uom, row.warehouse, doc.supplier_delivery_note, doc.fdirt_expected_qty, doc.fdirt_difference, doc.owner),
			(supplier, item, r["batch"], today(), 8, "Case", GEO, "DEL-77", 10, 2, user),
		)
		moves = stock.movements(r["batch"])
		self.assertEqual([(m.kind, m.qty, m.destination, m.user) for m in moves], [("Receipt", 8, "Georgetown", user)])
		b = stock.batch_info(r["batch"])  # FR-018
		self.assertEqual((str(b.expiry_date), str(b.best_before)), (FAR, "2030-06-30"))

	def test_fr016_batch_keeps_its_product(self):
		batch = frappe.get_doc("Batch", self.batch(self.item()))
		batch.item = self.item()
		with self.refused("keeps its product"):
			batch.save()

	def test_fr019_003_undated_batch_of_dated_product_is_held_and_listed(self):
		from fdirt.api import correction_list

		item = self.item(expiry=True)
		batch = self.batch(item, expiry_date=None)
		self.assertEqual((self.at(batch)["status"], self.at(batch)["available"]), ("On Hold", 0))
		self.assertIn(batch, [r["batch"] for r in correction_list()])
		with self.refused("not available"):
			self.order(item, 1)
		with self.as_role("GFD Warehouse Staff"), self.refused("not allowed"):
			services.correct_batch_dates(batch=batch, expiry_date=FAR, reason="Label found")
		with self.as_role("GFD Manager"):
			services.correct_batch_dates(batch=batch, expiry_date=FAR, reason="Label found")
		self.assertEqual(self.at(batch)["status"], "Available")
		self.assertNotIn(batch, [r["batch"] for r in correction_list()])

	def test_fr019_undated_product_is_not_held(self):
		self.assertEqual(self.at(self.batch(self.item(expiry=False)))["status"], "Available")

	def test_fr021_each_missing_field_is_named(self):
		item = self.item()
		for field, label in (("supplier", "Supplier"), ("item", "Product"), ("supplier_batch_code", "Batch code"), ("received_date", "Received date"), ("qty", "Quantity"), ("uom", "Unit"), ("warehouse", "Location"), ("delivery_reference", "Delivery reference")):
			args = dict(supplier=self.supplier(), item=item, supplier_batch_code="Z", qty=1, uom="Case", warehouse=GEO, received_date=today(), delivery_reference="D", expiry_date=FAR, request_id=self.rid())
			args[field] = "  " if field == "supplier_batch_code" else None
			with self.subTest(field), self.refused("Missing", label):
				services.receive_delivery(**args)

	def test_fr022_bad_quantities_are_refused(self):
		item = self.item()
		for bad in (0, "0", -4, "-4", "ten", "nan", "inf", "1e400", True, 1.5, "0.0001"):
			with self.subTest(bad), self.refused("Quantity"):
				self.receive(item, qty=bad)
		self.assertFalse(frappe.db.exists("Batch", {"item": item}))

	def test_kilograms_can_be_fractions(self):
		batch = self.batch(self.item(uom="Kg"), qty=12.345)
		self.assertEqual(self.have(batch), 12.345)

	def test_failed_receipt_leaves_nothing_behind(self):
		item = self.item()
		with self.refused("future"):
			self.receive(item, received_date=add_days(today(), 1))
		self.assertFalse(frappe.db.exists("Batch", {"item": item}))

	def test_repeat_delivery_with_different_dates_is_questioned(self):
		item, supplier = self.item(), self.supplier()
		self.batch(item, supplier, "K")
		with self.refused("already has expiry date"):
			self.receive(item, supplier, "K", expiry_date="2029-01-01")

	def test_same_delivery_reference_is_not_counted_twice(self):
		item, supplier = self.item(), self.supplier()
		batch = self.batch(item, supplier, "K", delivery_reference="DEL-1")
		with self.refused("already recorded"):
			self.receive(item, supplier, "K", delivery_reference="DEL-1")
		self.assertEqual(self.have(batch), 10)

	def test_expired_goods_are_recorded_but_not_sellable(self):
		batch = self.batch(self.item(), expiry_date=add_days(today(), -3))
		self.assertEqual((self.have(batch), self.at(batch)["status"], self.at(batch)["available"]), (10, "Expired", 0))


class TestCase1(Case):
	"""FR015-TC01: repeat deliveries of a known batch."""

	def receipts(self, batch):
		return frappe.db.sql_list(
			"select pr.supplier_delivery_note from `tabPurchase Receipt` pr join `tabPurchase Receipt Item` i on i.parent = pr.name where i.batch_no = %s and pr.docstatus = 1 order by pr.posting_date, pr.creation", batch)

	def batches(self, item):
		return frappe.get_all("Batch", filters={"item": item}, pluck="name")

	def test_a_same_warehouse(self):
		item, sup = self.item(uom="Bag"), self.supplier("Harbour View Foods")
		first = self.batch(item, sup, "FL-2611", 40, received_date="2026-12-01", delivery_reference="DEL-001", expiry_date="2027-11-30")
		again = self.receive(item, sup, "FL-2611", 25, received_date="2026-12-14", delivery_reference="DEL-002", expiry_date="2027-11-30")
		self.assertEqual((again["batch"], again["new_batch"]), (first, False))
		self.assertEqual(self.batches(item), [first])
		self.assertEqual(self.receipts(first), ["DEL-001", "DEL-002"])
		self.assertEqual(self.have(first), 65)

	def test_b_different_warehouse(self):
		item, sup = self.item(), self.supplier()
		first = self.batch(item, sup, "TU-2611", 30, LIN, received_date="2026-12-02", delivery_reference="DEL-003")
		self.receive(item, sup, "TU-2611", 18, NAM, received_date="2026-12-15", delivery_reference="DEL-004")
		self.assertEqual(self.batches(item), [first])
		self.assertEqual(stock.on_hand([first]), {(first, LIN): 30, (first, NAM): 18})

	def test_c_two_deliveries_on_one_day(self):
		item, sup = self.item(uom="Carton"), self.supplier()
		first = self.batch(item, sup, "PA-2611", 50, received_date="2026-12-03", delivery_reference="DEL-005")
		for ref in ("DEL-006", "DEL-007"):
			self.receive(item, sup, "PA-2611", 20, received_date="2026-12-16", delivery_reference=ref)
		self.assertEqual(self.batches(item), [first])
		self.assertEqual(self.receipts(first), ["DEL-005", "DEL-006", "DEL-007"])
		self.assertEqual(self.have(first), 90)

	def test_d_same_code_other_supplier(self):
		item, harbour, savannah = self.item(), self.supplier("Harbour"), self.supplier("Savannah")
		first = self.batch(item, harbour, "PB-2611", 24, LIN, received_date="2026-12-04", delivery_reference="DEL-008")
		second = self.batch(item, savannah, "PB-2611", 16, LIN, received_date="2026-12-17", delivery_reference="DEL-009")
		self.assertNotEqual(first, second)
		self.assertEqual((self.receipts(first), self.receipts(second)), (["DEL-008"], ["DEL-009"]))
		self.assertEqual(sum(stock.on_hand(items=[item], warehouses=[LIN]).values()), 40)
