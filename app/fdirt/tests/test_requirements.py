"""One test for each functional requirement, FR-001 to FR-096, checking its acceptance criterion in the SRS.

The other test files go deeper into the edge cases. Sign-in and refusals over the network are in scripts/webcheck.py.
"""

import csv
import io
from unittest.mock import patch

import frappe
from frappe.desk.search import search_link
from frappe.utils import add_days, getdate, today

from fdirt import access, api, audit, reports
from fdirt.setup import legacy
from fdirt.tests.base import BER, FAR, GEO, LIN, NAM, Case, json, orders, recall, services, stock

W, O, R, M, X, A, E = access.WAREHOUSE, access.ORDERS, access.RECALL, access.MANAGER, access.EXECUTIVE, access.ADMIN, access.EDITOR
TRANSIT = "Goods In Transit - GFD"


class Base(Case):
	def pick(self, doctype, text):
		"""What the selection list offers, as the screens ask for it."""
		return [r["value"] for r in search_link(doctype, text, filters={"disabled": 0}, page_length=50)]

	def edit(self, doctype, name, **values):
		doc = frappe.get_doc(doctype, name)
		doc.update(values)
		doc.save()
		return doc

	def adjust(self, batch, change, warehouse=GEO, reason="Recount", approve=True):
		name = services.request_adjustment(batch=batch, warehouse=warehouse, qty_change=change, reason=reason, request_id=self.rid())["name"]
		if approve:
			services.decide_adjustment(adjustment=name, approve=1, request_id=self.rid())
		return name

	def hold(self, batch, qty=None, kind="Quarantined", warehouse=GEO):
		return services.hold_stock(batch=batch, warehouse=warehouse, qty=qty, hold_type=kind, reason="Check", request_id=self.rid())["name"]

	def report(self, name, **filters):
		slug = frappe.scrub(name)
		return frappe.get_attr(f"fdirt.fdirt.report.{slug}.{slug}.execute")(filters)

	def offered(self, order, line=0):
		return [b["batch"] for b in orders.dispatch_options(order.name)["lines"][line]["batches"] if b["available"]]


class ProductAndSupplierRecords(Base):
	def test_fr001_two_products_can_not_share_a_sku(self):
		sku = self.item()
		with self.refused("already belongs to", error=frappe.DuplicateEntryError):
			frappe.get_doc({"doctype": "Item", "item_code": f" {sku} ", "item_name": "Second", "stock_uom": "Case"}).insert()
		self.assertEqual(frappe.db.count("Item", {"item_code": sku}), 1)

	def test_fr002_product_with_all_four_fields_is_found(self):
		sku = f"FOUR-{self.n}"
		with self.as_role(M):
			frappe.get_doc({"doctype": "Item", "item_code": sku, "item_name": f"Basmati {self.n}", "stock_uom": "Bag", "fdirt_storage_notes": "Keep dry"}).insert()
		self.assertIn(sku, self.pick("Item", f"Basmati {self.n}"))
		self.assertEqual(frappe.db.get_value("Item", sku, ["item_code", "item_name", "stock_uom", "fdirt_storage_notes"]), (sku, f"Basmati {self.n}", "Bag", "Keep dry"))

	def test_fr003_dated_and_undated_products_are_treated_differently(self):
		dated, undated = self.batch(self.item(expiry=True), expiry_date=None), self.batch(self.item(expiry=False), expiry_date=None)
		self.assertEqual((self.at(dated)["status"], self.at(undated)["status"]), ("On Hold", "Available"))

	def test_fr004_saved_supplier_is_found_and_can_be_received_from(self):
		with self.as_role(M):
			name = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"Essequibo Farms {self.n}", "fdirt_contact_name": "Joy", "fdirt_phone": "600-1111", "fdirt_email": "joy@example.com", "fdirt_address": "Anna Regina"}).insert().name
		item = self.item()
		with self.as_role(W, GEO):
			self.assertIn(name, self.pick("Supplier", f"quibo Farms {self.n}"))
			batch = self.batch(item, name)
		self.assertEqual(frappe.db.get_value("Batch", batch, "supplier"), name)

	def test_fr005_identifiers_stay_after_edits(self):
		place = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"Bartica {self.n}", "company": stock.company(), "parent_warehouse": frappe.db.get_value("Warehouse", GEO, "parent_warehouse")}).insert().name
		for doctype, name, change in (("Supplier", self.supplier(), {"supplier_name": "New name", "fdirt_phone": "1"}), ("Customer", self.customer(), {"customer_name": "New name", "fdirt_phone": "1"}), ("Warehouse", place, {"warehouse_name": f"Bartica Two {self.n}"})):
			with self.subTest(doctype):
				self.assertEqual(self.edit(doctype, name, **change).name, name)
				self.assertTrue(frappe.db.exists(doctype, name))
				with self.refused("never changes"):
					frappe.rename_doc(doctype, name, f"{name}-X", force=True)

	def test_fr006_duplicate_sku_shows_the_existing_product(self):
		sku = self.item(name="Red beans")
		with self.refused(sku, f"Red beans {self.n}", "/item/", error=frappe.DuplicateEntryError):
			frappe.get_doc({"doctype": "Item", "item_code": sku, "item_name": "Other", "stock_uom": "Case"}).insert()

	def test_fr007_updated_values_show_next_time(self):
		item, sup = self.item(), self.supplier()
		with self.as_role(M):
			self.edit("Item", item, item_name="Renamed", fdirt_storage_notes="Freeze")
			self.edit("Supplier", sup, fdirt_phone="600-2222")
		with self.as_role(W):
			i, s = frappe.get_doc("Item", item), frappe.get_doc("Supplier", sup)
		self.assertEqual((i.item_name, i.fdirt_storage_notes, s.fdirt_phone), ("Renamed", "Freeze", "600-2222"))

	def test_fr008_linked_records_become_inactive_but_stay_in_history(self):
		item, sup = self.item(), self.supplier()
		batch = self.batch(item, sup)
		for doctype, name in (("Item", item), ("Supplier", sup)):
			with self.subTest(doctype):
				self.assertIn(name, self.pick(doctype, name))
				with self.refused():
					frappe.delete_doc(doctype, name)
				self.edit(doctype, name, disabled=1)
				self.assertNotIn(name, self.pick(doctype, name))
		b = recall.trace(batch).batch
		self.assertEqual((b.item, b.supplier, bool(b.item_name), bool(b.supplier_name)), (item, sup, True, True))
		self.assertEqual(stock.movements(batch)[0].origin, b.supplier_name)

	def test_fr009_only_designated_roles_create_and_change_records(self):
		item, sup = self.item(), self.supplier()
		for role in access.ROLES:
			for doctype, name in (("Item", item), ("Supplier", sup)):
				for right in ("write", "create"):
					with self.subTest(f"{role} {right} {doctype}"):
						self.assertEqual(bool(frappe.has_permission(doctype, right, user=self.user(role))), role in (M, A, E))
		with self.as_role(W), self.refused(error=frappe.PermissionError):
			self.edit("Item", item, item_name="Mine")

	def test_fr010_part_of_a_sku_or_name_finds_records(self):
		a, b, sup = self.item(name="Evaporated milk"), self.item(name="Condensed milk"), self.supplier("Rupununi Dairy")
		self.assertLessEqual({a, b}, set(self.pick("Item", self.n)))
		self.assertEqual(self.pick("Item", a[2:]), [a])
		self.assertEqual(self.pick("Item", f"porated milk {self.n}"), [a])
		self.assertEqual(self.pick("Supplier", f"nuni Dairy {self.n}"), [sup])


class Receiving(Base):
	def test_fr011_the_same_code_from_two_suppliers_is_two_batches(self):
		item = self.item()
		a, b = self.batch(item, self.supplier(), "PB-1", 4), self.batch(item, self.supplier(), "PB-1", 6)
		self.assertNotEqual(a, b)
		self.assertEqual((self.have(a), self.have(b)), (4, 6))

	def test_fr012_00742_stays_00742(self):
		batch = self.batch(self.item(), code="00742")
		self.assertEqual(next(r["code"] for r in api.stock_board(text=batch)["rows"]), "00742")
		self.assertEqual(recall.trace(batch).batch.code, "00742")

	def test_fr013_every_value_shows_when_the_receipt_is_opened(self):
		item, sup = self.item(uom="Bag"), self.supplier()
		r = self.receive(item, sup, "K-9", 12, LIN, received_date="2026-12-02", delivery_reference="DEL-9", expiry_date="2027-05-01")
		with self.as_role(W, LIN):
			doc = frappe.get_doc("Purchase Receipt", r["name"])
			batch = frappe.get_doc("Batch", doc.items[0].batch_no)
		row = doc.items[0]
		self.assertEqual(
			(doc.supplier, row.item_code, batch.fdirt_supplier_batch_code, str(doc.posting_date), row.qty, row.uom, row.warehouse, doc.supplier_delivery_note, str(batch.expiry_date)),
			(sup, item, "K-9", "2026-12-02", 12, "Bag", LIN, "DEL-9", "2027-05-01"))

	def test_fr014_receipts_and_movements_name_their_user(self):
		item, sup = self.item(), self.supplier()
		with self.as_role(W, GEO) as receiver:
			r = self.receive(item, sup)
			self.transfer(r["batch"], 2, got=False)
		with self.as_role(M) as boss:
			self.adjust(r["batch"], -1)
		self.assertEqual(frappe.db.get_value("Purchase Receipt", r["name"], "owner"), receiver)
		self.assertEqual([m.user for m in stock.movements(r["batch"])], [receiver, receiver, boss])
		self.assertTrue(all(m.user_name for m in stock.movements(r["batch"])))

	def test_fr015_a_second_delivery_adds_to_the_batch(self):
		item, sup = self.item(), self.supplier()
		first, second = self.receive(item, sup, "K", 40), self.receive(item, sup, "K", 25)
		self.assertEqual((second["batch"], second["new_batch"], self.have(first["batch"])), (first["batch"], False, 65))
		self.assertEqual(frappe.db.count("Batch", {"item": item}), 1)

	def test_fr016_one_product_for_a_batch_and_many_batches_for_a_product(self):
		item = self.item()
		mine = {self.batch(item) for _ in range(3)}
		other = self.batch(self.item())
		with self.as_role(W):
			self.assertEqual(set(frappe.get_list("Batch", filters={"item": item}, pluck="name")), mine)
		with self.refused("keeps its product"):
			self.edit("Batch", other, item=item)

	def test_fr017_transfers_and_splits_keep_one_batch_record(self):
		item = self.item()
		batch = self.batch(item, qty=30)
		self.transfer(batch, 10, GEO, LIN)
		self.transfer(batch, 4, LIN, NAM)
		self.adjust(batch, -1)
		self.assertEqual(frappe.get_all("Batch", filters={"item": item}, pluck="name"), [batch])
		self.assertEqual([self.have(batch, w) for w in (GEO, LIN, NAM)], [19, 6, 4])

	def test_fr018_expiry_and_best_before_are_kept_apart(self):
		b = recall.trace(self.batch(self.item(), expiry_date="2027-08-31", best_before="2027-06-30")).batch
		self.assertEqual((str(b.expiry_date), str(b.best_before)), ("2027-08-31", "2027-06-30"))

	def test_fr019_missing_expiry_holds_the_batch_and_lists_it(self):
		r = self.receive(self.item(expiry=True), expiry_date=None)
		self.assertIn("on hold until a manager corrects it", r["message"])
		self.assertEqual((self.at(r["batch"])["status"], self.at(r["batch"])["available"]), ("On Hold", 0))
		self.assertIn(r["batch"], [x["batch"] for x in api.dashboard()["corrections"]])

	def test_fr020_eight_of_ten_is_eight_in_stock_and_two_noted(self):
		r = self.receive(self.item(), qty=8, expected_qty=10, delivery_reference="DEL-20")
		self.assertIn("2 short is noted against DEL-20", r["message"])
		self.assertEqual(self.have(r["batch"]), 8)
		self.assertEqual(frappe.db.get_value("Purchase Receipt", r["name"], ["fdirt_expected_qty", "fdirt_difference", "supplier_delivery_note"]), (10, 2, "DEL-20"))
		extra = self.receive(self.item(), qty=12, expected_qty=10)
		self.assertIn("2 extra", extra["message"])
		self.assertEqual((self.have(extra["batch"]), frappe.db.get_value("Purchase Receipt", extra["name"], "fdirt_difference")), (12, -2))

	def test_fr021_a_missing_detail_stops_the_save_and_is_named(self):
		item, sup = self.item(), self.supplier()
		good = dict(supplier=sup, item=item, supplier_batch_code="Z", qty=1, uom="Case", warehouse=GEO, received_date=today(), delivery_reference="D", expiry_date=FAR)
		for field, label in (("supplier", "Supplier"), ("item", "Product"), ("supplier_batch_code", "Batch code"), ("received_date", "Received date"), ("qty", "Quantity"), ("uom", "Unit"), ("warehouse", "Location")):
			with self.subTest(field), self.refused("Missing", label):
				services.receive_delivery(**{**good, field: None}, request_id=self.rid())
		self.assertFalse(frappe.db.exists("Batch", {"item": item}))

	def test_fr022_zero_negative_and_text_are_refused(self):
		item = self.item()
		for bad in (0, -5, "five", "", "5 cases"):
			with self.subTest(bad), self.refused("Quantity"):
				self.receive(item, qty=bad)
		self.assertFalse(frappe.db.exists("Batch", {"item": item}))

	def test_fr023_the_history_shows_one_receipt_for_the_quantity(self):
		batch = self.batch(self.item(), qty=17, warehouse=NAM)
		self.assertEqual([(m.kind, m.qty, m.destination) for m in stock.movements(batch)], [("Receipt", 17, "New Amsterdam")])


class Inventory(Base):
	def test_fr024_location_total_is_the_sum_of_its_batches(self):
		item = self.item()
		a, b = self.batch(item, qty=7), self.batch(item, qty=5)
		self.batch(item, qty=9, warehouse=LIN)
		board = api.stock_board(text=self.n)
		self.assertEqual({(t.location, t.batches, t.on_hand) for t in board["totals"]}, {("Georgetown", 2, 12), ("Linden", 1, 9)})
		self.assertEqual({r["batch"]: r["on_hand"] for r in board["rows"] if r["warehouse"] == GEO}, {a: 7, b: 5})

	def test_fr025_a_split_batch_shows_each_place_and_the_total(self):
		batch = self.batch(self.item(), qty=30)
		self.transfer(batch, 12)
		t = recall.trace(batch)
		self.assertEqual(({x.location: x.on_hand for x in t.locations}, t.total_on_hand), ({"Georgetown": 18, "Linden": 12}, 30))

	def test_fr026_warehouse_staff_transfer_without_approval(self):
		batch = self.batch(self.item(), qty=10)
		with self.as_role(W, GEO):
			sent = self.transfer(batch, 4, got=False)
		with self.as_role(W, LIN):
			services.confirm_transfer(transfer=sent, qty=4, request_id=self.rid())
		self.assertEqual((self.have(batch), self.have(batch, LIN)), (6, 4))
		for role in (O, R, X, A, E):
			with self.subTest(role), self.as_role(role), self.refused("not allowed to transfer stock"):
				self.transfer(batch, 1)

	def test_fr027_ten_sent_leaves_the_source_and_arrives_only_when_received(self):
		batch = self.batch(self.item(), qty=25)
		sent = self.transfer(batch, 10, got=False)
		self.assertEqual((self.have(batch), self.have(batch, LIN), self.have(batch, TRANSIT)), (15, 0, 10))
		t = next(x for x in services.open_transfers() if x.name == sent)
		self.assertEqual((t.batch, t.remaining, t.destination), (batch, 10, "Linden"))
		services.confirm_transfer(transfer=sent, qty=10, request_id=self.rid())
		self.assertEqual((self.have(batch), self.have(batch, LIN), self.have(batch, TRANSIT)), (15, 10, 0))

	def test_fr028_confirming_eight_of_ten_makes_eight_available(self):
		batch = self.batch(self.item(), qty=10)
		self.transfer(batch, 10, got=8)
		self.assertEqual((self.at(batch, LIN)["available"], self.have(batch, TRANSIT), self.at(batch, TRANSIT)["available"]), (8, 2, 0))

	def test_fr029_only_a_manager_with_a_reason_closes_a_difference(self):
		batch = self.batch(self.item(), qty=10)
		d = frappe.db.get_value("Transfer Discrepancy", {"transfer": self.transfer(batch, 10, got=8)})
		args = dict(discrepancy=d, resolution="Lost")
		for role in (W, O, R, A, X):
			with self.subTest(role), self.as_role(role), self.refused("not allowed"):
				services.resolve_discrepancy(**args, reason="x", request_id=self.rid())
		with self.as_role(M) as boss:
			with self.refused("Reason"):
				services.resolve_discrepancy(**args, request_id=self.rid())
			self.assertEqual(frappe.db.get_value("Transfer Discrepancy", d, "status"), "Open")
			services.resolve_discrepancy(**args, reason="Fell off the truck", request_id=self.rid())
		self.assertEqual(frappe.db.get_value("Transfer Discrepancy", d, ["status", "reason", "resolved_by"]), ("Resolved", "Fell off the truck", boss))

	def test_fr030_adjustment_waits_and_then_has_all_seven_values(self):
		batch = self.batch(self.item(), qty=10)
		with self.as_role(W, GEO) as staff:
			name = self.adjust(batch, -3, reason="Torn bags", approve=False)
		self.assertEqual((self.have(batch), frappe.db.get_value("Stock Adjustment", name, "status")), (10, "Pending Approval"))
		with self.as_role(M) as boss:
			services.decide_adjustment(adjustment=name, approve=1, request_id=self.rid())
		a = frappe.get_doc("Stock Adjustment", name)
		self.assertEqual((a.batch, a.warehouse, a.qty_change, a.reason, a.adjustment_date, a.entered_by, a.approved_by), (batch, GEO, -3, "Torn bags", getdate(today()), staff, boss))
		self.assertEqual(self.have(batch), 7)

	def test_fr031_the_original_and_the_correction_are_both_in_the_history(self):
		batch = self.batch(self.item(), qty=20)
		first = self.adjust(batch, -5, reason="Miscounted")
		second = services.request_adjustment(batch=batch, warehouse=GEO, qty_change=5, reason="Put back", corrects=first, request_id=self.rid())["name"]
		services.decide_adjustment(adjustment=second, approve=1, request_id=self.rid())
		self.assertEqual([(m.kind, m.qty) for m in stock.movements(batch)], [("Receipt", 20), ("Adjustment", -5), ("Adjustment", 5)])
		rows = self.report("Adjustment History", batch=batch)[1]
		self.assertEqual({r.name for r in rows}, {first, second})
		self.assertEqual((frappe.db.get_value("Stock Adjustment", second, "corrects"), self.have(batch)), (first, 20))

	def test_fr032_damaged_stock_stays_visible_and_its_end_is_recorded(self):
		for outcome, kind in (("Dispose", "Disposed"), ("Return to Supplier", "Returned to Supplier")):
			with self.subTest(outcome):
				batch = self.batch(self.item(), qty=10, warehouse=LIN)
				h = self.hold(batch, 4, "Damaged", LIN)
				self.assertEqual(self.at(batch, LIN), {"on_hand": 10, "held": 4, "reserved": 0, "available": 6, "status": "Available"})
				self.assertEqual([(x.location, x.hold_type, x.qty) for x in recall.trace(batch).holds], [("Linden", "Damaged", 4)])
				services.close_hold(hold=h, outcome=outcome, reason="Crushed", evidence="Photo", request_id=self.rid())
				last = stock.movements(batch)[-1]
				self.assertEqual((last.kind, last.qty, last.origin, self.have(batch, LIN)), (kind, 4, "Linden", 6))

	def test_fr033_withholding_five_lowers_available_by_five_only(self):
		batch = self.batch(self.item(), qty=20)
		self.hold(batch, 5, "Under Investigation")
		self.assertEqual((self.at(batch)["on_hand"], self.at(batch)["available"]), (20, 15))

	def test_fr034_held_stock_needs_authority_and_recalled_stock_does_not_move(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		self.hold(batch)
		args = dict(batch=batch, from_warehouse=GEO, to_warehouse=LIN, qty=10, reason="Cold room")
		with self.as_role(W), self.refused("not allowed to move held stock"):
			services.send_transfer(**args, request_id=self.rid())
		with self.as_role(M):
			sent = services.send_transfer(**args, request_id=self.rid())["name"]
			services.confirm_transfer(transfer=sent, qty=10, request_id=self.rid())
			with self.refused("not available"):
				self.order(item, 1, LIN, customer=self.as_admin(self.customer))
			self.confirm(batch, LIN)
			with self.refused("Recalled"):
				services.send_transfer(**{**args, "from_warehouse": LIN, "to_warehouse": GEO}, request_id=self.rid())

	def as_admin(self, make, *args):
		me = frappe.session.user
		frappe.set_user("Administrator")
		try:
			return make(*args)
		finally:
			frappe.set_user(me)

	def test_fr035_release_needs_authority_reason_evidence_and_no_active_hold(self):
		batch = self.batch(self.item())
		h = self.hold(batch)
		args = dict(hold=h, outcome="Release", reason="Clean", evidence="Lab 4")
		for role in (W, O, R, X, A):
			with self.subTest(role), self.as_role(role), self.refused("not allowed to release"):
				services.close_hold(**args, request_id=self.rid())
		for field in ("reason", "evidence"):
			with self.subTest(field), self.refused("Missing", field.title()):
				services.close_hold(**{**args, field: " "}, request_id=self.rid())
		issue = self.flag(batch)
		with self.refused("can't be released"):
			services.close_hold(**args, request_id=self.rid())
		with self.refused("Evidence"):
			recall.decide_issue(issue=issue, decision="Clear", reason="Clean", request_id=self.rid())
		recall.decide_issue(issue=issue, decision="Clear", reason="Clean", evidence="Lab 4", request_id=self.rid())
		with self.as_role(M):
			services.close_hold(**args, request_id=self.rid())
		self.assertEqual(self.at(batch)["available"], 10)
		self.assertEqual((frappe.db.get_value("Stock Hold", h, "evidence"), frappe.db.get_value("Batch Issue", issue, "evidence")), ("Lab 4", "Lab 4"))

	def test_fr036_minus_three_with_a_reason_takes_three_off_that_place(self):
		batch = self.batch(self.item(), qty=20)
		self.transfer(batch, 8)
		with self.refused("Reason"):
			self.adjust(batch, -3, LIN, reason="")
		self.adjust(batch, -3, LIN)
		self.assertEqual((self.have(batch), self.have(batch, LIN)), (12, 5))

	def test_fr037_every_value_shows_for_every_kind_of_movement(self):
		item = self.item()
		batch = self.batch(item, qty=100)
		self.transfer(batch, 10)
		for outcome in ("Returned to Source", "Lost"):
			d = frappe.db.get_value("Transfer Discrepancy", {"transfer": self.transfer(batch, 5, got=3)})
			services.resolve_discrepancy(discrepancy=d, resolution=outcome, reason="x", request_id=self.rid())
		self.adjust(batch, -1)
		order = self.order(item, 6)
		note = self.dispatch(order, batch, 6)["name"]
		line = frappe.get_doc("Delivery Note", note).items[0].name
		orders.record_return(delivery_note=note, lines=json.dumps([{"line": line, "qty": 2}]), reason="Late", request_id=self.rid())
		for outcome in ("Dispose", "Return to Supplier"):
			services.close_hold(hold=self.hold(batch, 1), outcome=outcome, reason="x", evidence="y", request_id=self.rid())
		moves = stock.movements(batch)
		self.assertEqual({m.kind for m in moves}, {"Receipt", "Transfer Sent", "Transfer Received", "Transfer Returned", "Lost in Transit", "Adjustment", "Dispatch", "Customer Return", "Disposed", "Returned to Supplier"})
		for m in moves:
			for value in ("kind", "batch", "qty", "origin", "destination", "happened_on", "user_name"):
				self.assertTrue(m[value], (m.kind, value))

	def test_fr038_the_quantity_shown_equals_the_sum_by_hand(self):
		item = self.item()
		batch = self.batch(item, qty=100)
		self.transfer(batch, 30, got=28)
		self.adjust(batch, -7)
		self.dispatch(self.order(item, 11), batch, 11)
		self.assertEqual({r["location"]: r["on_hand"] for r in api.stock_board(text=batch)["rows"]}, {"Georgetown": 100 - 30 - 7 - 11, "Linden": 28, "Goods In Transit": 2})
		for place in (GEO, LIN):
			self.assertEqual(sum(m.change for m in stock.movements(batch, warehouse=place)), self.have(batch, place))

	def test_fr039_no_movement_may_pass_below_zero(self):
		item = self.item()
		batch = self.batch(item, qty=5)
		order = self.order(item, 5)
		for name, act in (
			("transfer", lambda: self.transfer(batch, 6)), ("adjustment", lambda: self.adjust(batch, -6)),
			("dispatch", lambda: self.dispatch(order, batch, 6)), ("damage", lambda: self.hold(batch, 6)),
		):
			with self.subTest(name), self.refused("5"):
				act()
			self.assertEqual(self.have(batch), 5)

	def test_fr040_the_same_request_twice_is_recorded_once_and_says_so(self):
		batch, rid = self.batch(self.item(), qty=10), self.rid()
		args = dict(batch=batch, from_warehouse=GEO, to_warehouse=LIN, qty=4, request_id=rid)
		first, again = services.send_transfer(**args), services.send_transfer(**args)
		self.assertEqual((again["duplicate"], again["name"], self.have(batch)), (True, first["name"], 6))
		self.assertIn("already", again["message"].lower())

	def test_fr041_the_history_is_oldest_first(self):
		item, sup = self.item(), self.supplier()
		batch = self.batch(item, sup, "K", 10)
		self.transfer(batch, 2)
		self.receive(item, sup, "K", 5, received_date=add_days(today(), -9))
		moves = api.movement_history(batch=batch)
		self.assertEqual([(m.kind, m.qty) for m in moves], [("Receipt", 5), ("Receipt", 10), ("Transfer Sent", 2), ("Transfer Received", 2)])
		self.assertEqual([m.happened_on for m in moves], sorted(m.happened_on for m in moves))


class CustomerOrders(Base):
	def test_fr042_saved_customer_is_found_with_contact_and_delivery_details(self):
		with self.as_role(O):
			name = frappe.get_doc({"doctype": "Customer", "customer_name": f"Kaieteur Grocery {self.n}", "fdirt_contact_name": "Ray", "fdirt_phone": "600-4242", "fdirt_email": "ray@example.com", "fdirt_address": "4 Main St"}).insert().name
			self.assertIn(name, self.pick("Customer", f"teur Grocery {self.n}"))
			doc = frappe.get_doc("Customer", name)
			doc.apply_fieldlevel_read_permissions()
		self.assertRegex(name, r"^CUST-\d+$")
		self.assertEqual((doc.customer_name, doc.fdirt_contact_name, doc.fdirt_phone, doc.fdirt_email, doc.fdirt_address), (f"Kaieteur Grocery {self.n}", "Ray", "600-4242", "ray@example.com", "4 Main St"))

	def test_fr043_an_order_keeps_its_five_parts(self):
		a, b, customer = self.item(), self.item(), self.customer()
		self.batch(a), self.batch(b)
		with self.as_role(O):
			order = self.order([(a, 3), (b, 4)], None, customer=customer)
			found = frappe.get_list("Sales Order", filters={"customer": customer}, fields=["name", "delivery_date", "fdirt_status"])
		self.assertEqual(found, [{"name": order.name, "delivery_date": getdate(add_days(today(), 7)), "fdirt_status": "Pending"}])
		self.assertEqual([(r.item_code, r.qty) for r in order.items], [(a, 3), (b, 4)])

	def test_fr044_six_of_ten_dispatched_shows_six_and_four(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		order = self.order(item, 10)
		self.dispatch(order, batch, 6)
		shown = api.order_view(order.name)["lines"][0]
		self.assertEqual((shown["ordered"], shown["dispatched"], shown["outstanding"]), (10, 6, 4))

	def test_fr045_every_order_has_its_own_number(self):
		item = self.item()
		names = [self.order(item, 1, submit=False).name for _ in range(12)]
		self.assertEqual(len(set(names)), 12)
		for n in names:
			self.assertRegex(n, r"^ORD-\d+$")

	def test_fr046_the_status_follows_the_dispatches(self):
		item = self.item()
		batch = self.batch(item, qty=20)
		order = self.order(item, 10)
		seen = [self.status(order)]
		for qty in (4, 6):
			self.dispatch(order, batch, qty)
			seen.append(self.status(order))
		other = self.order(item, 2)
		other.cancel()
		self.assertEqual([*seen, self.status(other)], ["Pending", "Partially Dispatched", "Fully Dispatched", "Cancelled"])

	def test_fr047_confirming_reserves_and_a_draft_does_not(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		order = self.order(item, 6, submit=False)
		self.assertEqual((self.at(batch)["reserved"], self.at(batch)["available"]), (0, 10))
		order.submit()
		self.assertEqual((self.at(batch)["reserved"], self.at(batch)["available"]), (6, 4))

	def test_fr048_ten_against_six_reserves_six_and_shows_four(self):
		item = self.item()
		self.batch(item, qty=6)
		line = self.line(self.order(item, 10))
		self.assertEqual((line["reserved"], line["unallocated"]), (6, 4))

	def test_fr049_reserved_stock_is_not_reserved_again(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		first, second = self.order(item, 7), self.order(item, 7)
		self.assertEqual((self.booked(first), self.booked(second)), ({batch: 7}, {batch: 3}))
		with self.refused("not available"):
			self.order(item, 1)

	def test_fr050_only_a_dispatch_lowers_the_stock_on_hand(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		order = self.order(item, 6)
		self.assertEqual(self.have(batch), 10)
		self.dispatch(order, batch, 6)
		self.assertEqual(self.have(batch), 4)

	def test_fr051_a_smaller_or_cancelled_order_gives_stock_back(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		order = self.order(item, 8)
		orders.change_quantity(order=order.name, line=order.items[0].name, qty=5)
		self.assertEqual(self.at(batch)["available"], 5)
		frappe.get_doc("Sales Order", order.name).cancel()
		self.assertEqual((self.at(batch)["available"], self.at(batch)["reserved"]), (10, 0))

	def test_fr052_an_untouched_order_can_be_cancelled_a_dispatched_one_can_not(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		with self.as_role(O):
			order = self.order(item, 4, customer=self.as_admin(self.customer))
			order.cancel()
		self.assertEqual((self.status(order), self.booked(order), self.at(batch)["available"]), ("Cancelled", {}, 10))
		started = self.order(item, 4)
		self.dispatch(started, batch, 1)
		with self.refused("can't be cancelled"):
			frappe.get_doc("Sales Order", started.name).cancel()

	as_admin = Inventory.as_admin

	def test_fr053_a_completed_dispatch_can_not_be_changed_or_removed(self):
		item = self.item()
		batch = self.batch(item)
		order = self.order(item, 4)
		note = self.dispatch(order, batch, 4)["name"]
		with self.refused("can't be cancelled"):
			frappe.get_doc("Delivery Note", note).cancel()
		with self.refused():
			frappe.delete_doc("Delivery Note", note, force=True)
		doc = frappe.get_doc("Delivery Note", note)
		doc.items[0].qty = 1
		with self.refused():
			doc.save()
		self.assertEqual([(d["dispatch"], d["qty"]) for d in api.order_view(order.name)["dispatches"]], [(note, 4)])

	def test_fr054_returned_stock_waits_for_a_manager(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		note = self.dispatch(self.order(item, 6), batch, 6)["name"]
		line = frappe.get_doc("Delivery Note", note).items[0].name
		orders.record_return(delivery_note=note, lines=json.dumps([{"line": line, "qty": 2}]), reason="Refused", request_id=self.rid())
		self.assertEqual((self.at(batch)["on_hand"], self.at(batch)["available"]), (6, 4))
		h = frappe.db.get_value("Stock Hold", {"batch": batch, "status": "Active"})
		with self.as_role(W), self.refused("not allowed"):
			services.close_hold(hold=h, outcome="Release", reason="ok", evidence="ok", request_id=self.rid())
		with self.as_role(M):
			services.close_hold(hold=h, outcome="Release", reason="Sealed", evidence="Checked", request_id=self.rid())
		self.assertEqual(self.at(batch)["available"], 6)

	def test_fr055_four_searches_find_the_order(self):
		item, customer = self.item(), self.customer()
		self.batch(item)
		order = self.order(item, 2, customer=customer)
		for role in (O, M):
			with self.as_role(role):
				for where in ({"customer": customer}, {"name": order.name}, {"fdirt_status": "Pending"}, {"transaction_date": today()}):
					with self.subTest(f"{role} {where}"):
						self.assertIn(order.name, frappe.get_list("Sales Order", filters=where, pluck="name", limit_page_length=0))


class Dispatching(Base):
	def test_fr056_dispatch_is_only_for_open_orders(self):
		item = self.item()
		batch = self.batch(item, qty=30)
		order = self.order(item, 4)
		with self.as_role(O):
			self.dispatch(order, batch, 3)
			self.dispatch(order, batch, 1)
			with self.refused("Fully Dispatched"):
				self.dispatch(order, batch, 1)
		gone = self.order(item, 4)
		gone.cancel()
		with self.refused("Cancelled"):
			self.dispatch(gone, batch, 1)

	def test_fr057_the_batch_really_sent_is_the_one_saved(self):
		item = self.item()
		early, late = self.batch(item, qty=10, expiry_date="2027-03-01"), self.batch(item, qty=10, expiry_date="2027-09-01")
		order = self.order(item, 5)
		self.assertEqual(self.offered(order)[0], early)
		note = self.dispatch(order, late, 5)["name"]
		row = frappe.get_doc("Delivery Note", note).items[0]
		self.assertEqual((row.batch_no, row.warehouse, row.qty, self.have(early), self.have(late)), (late, GEO, 5, 10, 5))
		for field, label in (("batch", "Batch"), ("warehouse", "Location"), ("qty", "Quantity")):
			line = {"line": order.items[0].name, "batch": late, "warehouse": GEO, "qty": 1, field: None}
			with self.subTest(field), self.refused("Missing", label):
				orders.dispatch_order(order=order.name, lines=json.dumps([line]), request_id=self.rid())

	def test_fr058_a_batch_withheld_after_reserving_is_refused_at_dispatch(self):
		item = self.item()
		batch = self.batch(item)
		order = self.order(item, 5)
		self.assertEqual(self.booked(order), {batch: 5})
		self.hold(batch)
		with self.refused(batch, "On Hold"):
			self.dispatch(order, batch, 5)
		self.assertEqual(self.have(batch), 10)

	def test_fr059_earliest_expiry_then_earliest_received(self):
		item = self.item()
		late = self.batch(item, expiry_date="2028-01-01", received_date="2026-10-01")
		newer = self.batch(item, expiry_date="2027-06-01", received_date="2026-12-05")
		older = self.batch(item, expiry_date="2027-06-01", received_date="2026-11-05")
		order = self.order(item, 12)
		self.assertEqual(self.offered(order), [older, newer, late])
		self.assertEqual(self.booked(order), {older: 10, newer: 2})

	def test_fr060_undated_products_go_first_in_first_out(self):
		item = self.item(expiry=False)
		second, first = self.batch(item, received_date="2026-12-10"), self.batch(item, received_date="2026-12-01")
		order = self.order(item, 12)
		self.assertEqual(self.offered(order), [first, second])
		self.assertEqual(self.booked(order), {first: 10, second: 2})

	def test_fr061_expired_held_and_recalled_batches_are_never_used(self):
		item = self.item()
		expired, held, recalled = self.batch(item, expiry_date=add_days(today(), -1)), self.batch(item), self.batch(item)
		self.hold(held)
		self.confirm(recalled)
		good = self.batch(item, qty=5)
		order = self.order(item, 40)
		self.assertEqual((self.offered(order), self.booked(order)), ([good], {good: 5}))
		for batch, status in ((expired, "Expired"), (held, "On Hold"), (recalled, "Recalled")):
			with self.subTest(status), self.refused(batch, status):
				self.dispatch(order, batch, 1)

	def test_fr062_the_date_that_blocks_is_named(self):
		yesterday = add_days(today(), -1)
		for dates, words in (({"expiry_date": yesterday}, "passed its expiry date on"), ({"best_before": yesterday}, "passed its best-before date on")):
			with self.subTest(words):
				item = self.item()
				good, batch = self.batch(item), self.batch(item, **dates)
				self.assertTrue(good)
				with self.refused(words, frappe.utils.formatdate(yesterday)):
					self.dispatch(self.order(item, 2), batch, 1)

	def test_fr063_a_reserved_batch_that_passes_its_date_is_listed(self):
		for field in ("expiry_date", "fdirt_best_before"):
			with self.subTest(field):
				item = self.item()
				batch = self.batch(item)
				order = self.order(item, 5)
				self.assertNotIn(order.name, [r.order for r in self.report("Reallocation List")[1]])
				frappe.db.set_value("Batch", batch, field, add_days(today(), -1))  # a night passes
				orders.nightly()
				self.assertIn(order.name, [r.order for r in self.report("Reallocation List")[1]])
				self.assertEqual(frappe.db.get_value("Sales Order", order.name, "fdirt_reallocate"), 1)

	def test_fr064_six_from_five_is_refused_and_five_may_go(self):
		item = self.item()
		batch = self.batch(item, qty=5)
		order = self.order(item, 6)
		with self.refused("only 5", "1 short"):
			self.dispatch(order, batch, 6)
		self.assertEqual(self.have(batch), 5)
		self.dispatch(order, batch, 5)
		self.assertEqual((self.have(batch), self.line(order)["outstanding"], self.status(order)), (0, 1, "Partially Dispatched"))


class Recalls(Base):
	def test_fr065_staff_without_manager_rights_can_flag(self):
		for role in (W, O, R):
			with self.subTest(role):
				batch = self.batch(self.item())
				with self.as_role(role) as who:
					issue = self.flag(batch, GEO, "Bad smell")
				self.assertEqual(frappe.db.get_value("Batch Issue", issue, ["batch", "warehouse", "reason", "raised_by"]), (batch, GEO, "Bad smell", who))

	def test_fr066_both_locations_are_held_at_once(self):
		batch = self.batch(self.item(), qty=10)
		self.transfer(batch, 4)
		self.flag(batch)
		self.assertEqual([(self.at(batch, w)["held"], self.at(batch, w)["available"]) for w in (GEO, LIN)], [(6, 0), (4, 0)])

	def test_fr067_every_attempt_on_a_held_batch_is_refused(self):
		item = self.item()
		batch = self.batch(item, qty=20)
		order = self.order(item, 10)
		self.transfer(batch, 5)
		self.flag(batch)
		for place in (GEO, LIN):
			for qty in (1, 5):
				with self.subTest(f"{place} {qty}"), self.refused(batch, "On Hold"):
					self.dispatch(order, batch, qty, place)
		self.assertEqual((self.have(batch), self.have(batch, LIN)), (15, 5))

	def test_fr068_the_batch_shows_who_flagged_who_decided_and_where(self):
		batch = self.batch(self.item())
		with self.as_role(W, LIN) as staff:
			issue = self.flag(batch, LIN)
		with self.as_role(M) as boss:
			recall.decide_issue(issue=issue, decision="Confirm Recall", reason="Lab", warehouse=GEO, request_id=self.rid())
		i = recall.trace(batch).issues[0]
		self.assertEqual((i.raised_by, i.location, i.decided_by, i.decision_location_name), (staff, "Linden", boss, "Georgetown"))

	def test_fr069_a_flag_without_batch_place_or_reason_is_refused(self):
		batch = self.batch(self.item())
		for change, words in (({"batch": "BATCH-NONE"}, "No batch was found"), ({"batch": None}, "Batch"), ({"warehouse": None}, "Location"), ({"warehouse": "Nowhere"}, "not found"), ({"reason": ""}, "Reason")):
			with self.subTest(words), self.refused(words):
				recall.flag_batch(**{"batch": batch, "warehouse": GEO, "reason": "x", **change}, request_id=self.rid())
		self.assertEqual((frappe.db.count("Batch Issue", {"batch": batch}), self.at(batch)["status"]), (0, "Available"))

	def test_fr070_a_hold_that_fails_somewhere_is_pending_attention(self):
		batch = self.batch(self.item(), qty=10)
		self.transfer(batch, 4)
		real = recall.hold_location
		with patch("fdirt.recall.hold_location", lambda i, w, q: real(i, w, q) if w == GEO else 1 / 0):
			r = recall.flag_batch(batch=batch, warehouse=GEO, reason="x", request_id=self.rid())
		self.assertIn("Pending Attention", r["message"])
		doc = frappe.get_doc("Batch Issue", r["name"])
		self.assertEqual((doc.hold_status, {x.warehouse: x.hold_status for x in doc.locations}), ("Pending Attention", {GEO: "Held", LIN: "Failed"}))

	def test_fr071_reversal_needs_authority_and_keeps_the_recall(self):
		batch = self.batch(self.item())
		issue = self.confirm(batch)
		args = dict(issue=issue, review="10 sealed cases", reason="Wrong batch")
		for role in (W, O, R, X, A):
			with self.subTest(role), self.as_role(role), self.refused("not allowed"):
				recall.reverse_recall(**args, request_id=self.rid())
		with self.as_role(M) as boss:
			recall.reverse_recall(**args, request_id=self.rid())
		t = recall.trace(batch)
		self.assertEqual((t.issues[0].decision, t.issues[0].status, t.reversals[0].reversed_by, t.reversals[0].reason, t.batch.status), ("Confirm Recall", "Reversed", boss, "Wrong batch", "Available"))
		self.assertTrue(frappe.db.exists("Audit Entry", {"reference_doctype": "Recall Reversal", "reference_name": t.reversals[0].name}))


class Tracing(Base):
	def supply(self, item, batch, rows):
		return [(c, self.dispatch(self.order(item, q, customer=c), batch, q)["name"], q) for c, q in ((self.customer(), q) for q in rows)]

	def test_fr072_supplier_product_or_code_finds_the_batch(self):
		item, sup = self.item(name="Sardines"), self.supplier("Atlantic")
		batch = self.batch(item, sup, f"AT-{self.n}")
		with self.as_role(R):
			for text in (f"Atlantic {self.n}", f"Sardines {self.n}", item, f"AT-{self.n}"):
				with self.subTest(text):
					self.assertEqual([r.name for r in recall.search_batches(text)], [batch])

	def test_fr073_supplier_product_batch_and_stock_with_status(self):
		item, sup = self.item(), self.supplier()
		batch = self.batch(item, sup, "K-73", 20)
		self.transfer(batch, 6)
		self.hold(batch, warehouse=LIN)
		t = recall.trace(batch)
		self.assertEqual((t.batch.supplier, t.batch.item, t.batch.name, t.batch.code), (sup, item, batch, "K-73"))
		self.assertEqual({(x.location, x.on_hand, x.status) for x in t.locations}, {("Georgetown", 14, "Available"), ("Linden", 6, "On Hold")})

	def test_fr074_every_movement_in_date_order(self):
		batch = self.batch(self.item(), qty=20, received_date=add_days(today(), -5))
		self.transfer(batch, 6, GEO, LIN)
		self.transfer(batch, 2, LIN, BER)
		moves = recall.trace(batch).movements
		self.assertEqual([(m.kind, m.qty, m.destination) for m in moves], [("Receipt", 20, "Georgetown"), ("Transfer Sent", 6, "In transit to Linden"), ("Transfer Received", 6, "Linden"), ("Transfer Sent", 2, "In transit to Berbice"), ("Transfer Received", 2, "Berbice")])
		self.assertEqual([m.happened_on for m in moves], sorted(m.happened_on for m in moves))

	def test_fr075_three_customers_with_correct_details(self):
		item = self.item()
		batch = self.batch(item, qty=60)
		sent = self.supply(item, batch, (5, 6, 7))
		rows = recall.trace(batch).supplied
		self.assertEqual([(r.customer, r.dispatch, r.qty, r.dispatched_on, r.order_status) for r in rows], [(c, n, q, getdate(today()), "Fully Dispatched") for c, n, q in sent])
		self.assertTrue(all(r.order.startswith("ORD-") for r in rows))

	def test_fr076_a_reservation_does_not_count_as_supplied(self):
		item = self.item()
		batch = self.batch(item, qty=60)
		self.supply(item, batch, (5,))
		waiting = self.order(item, 9)
		t = recall.trace(batch)
		self.assertEqual((t.total_supplied, t.customers, [(x.order, x.qty) for x in t.outstanding]), (5, 1, [(waiting.name, 9)]))
		self.assertNotIn(waiting.name, [x.order for x in t.supplied])

	def test_fr077_a_note_shows_the_next_time(self):
		batch = self.batch(self.item())
		with self.as_role(R) as who:
			recall.add_note(batch=batch, note="Supplier phoned")
		n = recall.trace(batch).notes[0]
		self.assertEqual((n.note, n.noted_by, bool(n.noted_on)), ("Supplier phoned", who, True))

	def test_fr078_nothing_dispatched_is_an_empty_list_with_the_held_stock(self):
		batch = self.batch(self.item(), qty=12)
		self.hold(batch, 5)
		t = recall.trace(batch)
		self.assertEqual((t.supplied, t.customers, t.total_supplied, t.missing), ([], 0, 0, []))
		self.assertEqual([(x.on_hand, x.held) for x in t.locations], [(12, 5)])


class Reports(Base):
	def ready(self):
		item, sup = self.item(name="Cheese"), self.supplier("Dairy")
		batch = self.batch(item, sup, f"CH-{self.n}", 50)
		self.transfer(batch, 10)
		self.dispatch(self.order(item, 5, customer=self.customer("Corner Shop")), batch, 5)
		self.order(item, 8, customer=self.customer("Later Shop"))
		self.confirm(batch)
		return batch

	def test_fr079_the_report_has_every_part(self):
		batch = self.ready()
		with self.as_role(R):
			html = recall.view_report(recall.generate_report(batch=batch)["name"])
		for part in (f"Dairy {self.n}", f"Cheese {self.n}", batch, f"CH-{self.n}", "Remaining stock by location", "Recalled", "Stock movement history", "Transfer Received", "Customers and orders already supplied", f"Corner Shop {self.n}", "Fully Dispatched"):
			self.assertIn(part, html)

	def test_fr080_outstanding_orders_have_their_own_place(self):
		html = recall.view_report(recall.generate_report(batch=self.ready())["name"])
		supplied, waiting = html.split("Open orders reserved against this batch")
		self.assertIn(f"Corner Shop {self.n}", supplied)
		self.assertNotIn(f"Later Shop {self.n}", supplied)
		self.assertIn(f"Later Shop {self.n}", waiting)
		needs = [r["customer"] for r in api.dashboard()["needs"]]
		self.assertTrue(any(f"Later Shop {self.n}" in c for c in needs))
		self.assertFalse(any(f"Corner Shop {self.n}" in c for c in needs))

	def test_fr081_a_report_is_a_draft_until_it_matches_and_is_confirmed(self):
		batch = self.batch(self.item(), qty=10)
		with self.as_role(R) as who:
			name = recall.generate_report(batch=batch)["name"]
			self.assertEqual(frappe.db.get_value("Recall Report", name, "status"), "Draft")
			self.assertIn("Draft, not yet confirmed", recall.view_report(name))
			frappe.set_user("Administrator")
			self.adjust(batch, -1)
			frappe.set_user(who)
			with self.refused("changed after this draft"):
				recall.confirm_report(name)
			fresh = recall.generate_report(batch=batch)["name"]
			recall.confirm_report(fresh)
		self.assertEqual(frappe.db.get_value("Recall Report", fresh, ["status", "confirmed_by"]), ("Confirmed", who))

	def test_fr082_the_pdf_opens_and_holds_the_report(self):
		from pypdf import PdfReader

		batch = self.ready()
		name = recall.generate_report(batch=batch)["name"]
		recall.export_report_pdf(name)
		pages = PdfReader(io.BytesIO(frappe.local.response.filecontent)).pages
		text = " ".join(" ".join(p.extract_text() for p in pages).split())
		for words in (name, batch, f"Corner Shop {self.n}", f"Later Shop {self.n}"):
			self.assertIn(words, text)
		self.assertTrue(frappe.local.response.filename.endswith(".pdf"))

	def export(self, report, kind, **filters):
		for key in ("filecontent", "filename", "type"):
			frappe.local.response.pop(key, None)
		frappe.local.form_dict = frappe._dict(report_name=report, file_format_type=kind, filters=json.dumps(filters))
		reports.export_query()
		return frappe.local.response.filecontent

	def every_report(self):
		names = frappe.get_all("Report", filters={"module": "FDIRT"}, pluck="name", order_by="name")
		self.assertEqual(len(names), 12)
		return names

	def sheet(self, report, content, kind):
		if kind == "CSV":
			return list(csv.reader(io.StringIO(content.decode())))
		from openpyxl import load_workbook

		return [["" if v is None else str(v) for v in row] for row in load_workbook(io.BytesIO(content)).active.iter_rows(values_only=True)]

	def check_files(self, kind):
		self.ready()
		frappe.set_user(self.user(M))
		for report in self.every_report():
			with self.subTest(report):
				shown = self.report(report)
				rows = self.sheet(report, self.export(report, kind), kind)
				head = [c["label"] for c in shown[0]]
				at = next(i for i, r in enumerate(rows) if r[: len(head)] == head)
				self.assertGreaterEqual(len([r for r in rows[at + 1 :] if any(r)]), len(shown[1]))
				facts = {r[0]: r[1] for r in rows[:at] if len(r) > 1 and r[0]}
				self.assertEqual((facts["Report"], facts["Made by"], facts["Showing"], bool(facts["Made on"])), (report, M, "everything", True))
				self.assertTrue(frappe.local.response.filename.endswith(".csv" if kind == "CSV" else ".xlsx"))

	def test_fr083_every_other_report_exports_as_csv(self):
		self.check_files("CSV")

	def test_fr084_every_other_report_exports_as_excel(self):
		self.check_files("Excel")

	def test_fr085_who_when_and_how_are_kept(self):
		batch = self.ready()
		with self.as_role(R) as who:
			doc = frappe.get_doc("Recall Report", recall.generate_report(batch=batch)["name"])
			self.assertEqual((doc.generated_by, bool(doc.generated_on)), (who, True))
			self.assertIn(batch, doc.criteria)
			html = recall.view_report(doc.name)
			for words in ("Made by", "Selected by", doc.criteria):
				self.assertIn(words, html)
			result = reports.run("Batch Movements", json.dumps({"batch": batch}))
			self.assertIn(f"Showing: Batch: {batch}", result["message"])
			self.export("Batch Movements", "CSV", batch=batch)
		kept = frappe.get_all("Audit Entry", filters={"reference_doctype": "Report", "reference_name": "Batch Movements", "user": who}, fields=["action", "summary"], order_by="creation")
		self.assertEqual({(k.action, k.summary) for k in kept}, {("Report made", f"Showing: Batch: {batch}"), ("Exported", f"Showing: Batch: {batch}")})

	def test_fr086_a_missing_link_marks_the_report_incomplete(self):
		old = legacy.load(self.item(), self.supplier(), "OLD", {GEO: 6}, self.customer(), GEO, 2, FAR)
		r = recall.generate_report(batch=old.batch)
		self.assertEqual(r["completeness"], "Incomplete")
		self.assertIn("Movement history", frappe.db.get_value("Recall Report", r["name"], "missing_sections"))
		self.assertIn("This report is incomplete", recall.view_report(r["name"]))

	def test_fr087_a_failed_export_gives_an_error_and_no_file(self):
		frappe.local.response.pop("filecontent", None)
		name = recall.generate_report(batch=self.batch(self.item()))["name"]
		with patch("fdirt.recall.make_pdf", side_effect=OSError("disk full")), self.refused("could not be made", "try again"):
			recall.export_report_pdf(name)
		self.assertFalse(frappe.local.response.get("filecontent"))
		for kind, broken in (("CSV", "frappe.desk.utils.get_csv_bytes"), ("Excel", "frappe.utils.xlsxutils.make_xlsx")):
			with self.subTest(kind):
				with patch(broken, side_effect=OSError("disk full")), self.refused("could not be exported", "no file was saved"):
					self.export("Stock by Location", kind)
				self.assertFalse(frappe.local.response.get("filecontent"))
				self.assertTrue(self.export("Stock by Location", kind))  # trying again works


class AccessAndHistory(Base):
	def test_fr088_every_role_can_be_given_at_a_location(self):
		for role in access.ROLES:
			with self.subTest(role):
				user = self.user(role, LIN)
				self.assertIn(role, frappe.get_roles(user))
				self.assertEqual(access.permitted_locations(user=user), {LIN})

	def test_fr089_nothing_works_without_signing_in(self):
		frappe.set_user("Guest")
		for act in (api.stock_board, api.dashboard, recall.search_batches, lambda: self.flag("x"), lambda: self.receive_nothing(), lambda: reports.run("Stock by Location")):
			with self.refused(error=frappe.PermissionError):
				act()

	def receive_nothing(self):
		services.receive_delivery(warehouse=GEO, request_id="x")

	def test_fr090_actions_outside_a_role_are_refused(self):
		item = self.item()
		batch = self.batch(item, qty=20)
		order, issue = self.order(item, 2), None
		h, adj = self.hold(batch, 1), self.adjust(batch, -1, approve=False)
		disc = frappe.db.get_value("Transfer Discrepancy", {"transfer": self.transfer(batch, 4, got=3)})
		moving = self.transfer(batch, 1, got=False)
		note = self.dispatch(order, batch, 1)["name"]
		issue = self.confirm(self.batch(self.item()))
		rid = lambda: self.rid()
		do = {
			"receive": lambda: services.receive_delivery(warehouse=GEO, request_id=rid()),
			"transfer": lambda: services.send_transfer(batch=batch, from_warehouse=GEO, to_warehouse=LIN, qty=1, request_id=rid()),
			"confirm_transfer": lambda: services.confirm_transfer(transfer=moving, qty=1, request_id=rid()),
			"request_adjustment": lambda: services.request_adjustment(batch=batch, warehouse=GEO, qty_change=-1, reason="x", request_id=rid()),
			"hold_stock": lambda: services.hold_stock(batch=batch, warehouse=GEO, qty=1, hold_type="Damaged", reason="x", request_id=rid()),
			"dispatch": lambda: self.dispatch(order, batch, 1),
			"order": lambda: orders.change_quantity(order=order.name, line=order.items[0].name, qty=1),
			"return": lambda: orders.record_return(delivery_note=note, lines="[]", reason="x", request_id=rid()),
			"flag": lambda: self.flag(batch), "trace": lambda: recall.trace(batch), "view_stock": api.stock_board, "dashboard": api.dashboard,
			"note": lambda: recall.add_note(batch=batch, note="x"), "report": lambda: recall.generate_report(batch=batch),
			"view_report": lambda: recall.view_report("x"), "archive": lambda: recall.archive("Investigation Note", "x"),
			"approve_adjustment": lambda: services.decide_adjustment(adjustment=adj, approve=1, request_id=rid()),
			"resolve_discrepancy": lambda: services.resolve_discrepancy(discrepancy=disc, resolution="Lost", reason="x", request_id=rid()),
			"release_hold": lambda: services.close_hold(hold=h, outcome="Release", reason="x", evidence="y", request_id=rid()),
			"remove_stock": lambda: services.remove_stock(batch=batch, warehouse=GEO, qty=1, outcome="Dispose", reason="x", request_id=rid()),
			"decide_recall": lambda: recall.decide_issue(issue=issue, decision="Clear", reason="x", evidence="y", request_id=rid()),
			"reverse_recall": lambda: recall.reverse_recall(issue=issue, review="x", reason="y", request_id=rid()),
			"correct_dates": lambda: services.correct_batch_dates(batch=batch, expiry_date=FAR, reason="x"),
		}
		self.assertEqual(set(access.ACTIONS) - set(do), {"move_held"})  # FR-034's test covers it
		tried = 0
		for action, act in do.items():
			for role in access.ROLES:
				if role not in access.ACTIONS[action][0]:
					with self.subTest(f"{role}: {action}"), self.as_role(role), self.refused("You are not allowed to", error=frappe.PermissionError):
						act()
					tried += 1
		self.assertGreater(tried, 80)

	def test_fr090_093_refused_before_anything_is_looked_up(self):
		"""Someone without the right must not learn whether a record exists, and the attempt must be logged."""
		calls = {
			"decide_recall": (recall.decide_issue, {"issue": "x"}), "reverse_recall": (recall.reverse_recall, {}), "approve_adjustment": (services.decide_adjustment, {}),
			"release_hold": (services.close_hold, {}), "resolve_discrepancy": (services.resolve_discrepancy, {"discrepancy": "x", "resolution": "Lost", "reason": "x"}),
			"order": (orders.reallocate, {"order": "x"}), "dispatch": (orders.dispatch_options, {"order": "x"}), "return": (orders.record_return, {}), "report": (recall.generate_report, {}),
			"archive": (recall.archive, {"doctype": "Recall Report", "name": "x"}), "view_report": (recall.view_report, {"report": "x"}), "note": (recall.add_note, {}), "trace": (recall.trace, {"batch": "x"}), "correct_dates": (services.correct_batch_dates, {"batch": "x"}),
		}
		for action, (act, args) in calls.items():
			for role in (r for r in access.ROLES if r not in access.ACTIONS[action][0]):
				frappe.local.fdirt_denied = None
				with self.subTest(f"{role}: {action}"), self.as_role(role), self.refused("You are not allowed to", error=frappe.PermissionError):
					act(**args)
				self.assertEqual(frappe.local.fdirt_denied["action"], action)

	def test_fr091_warehouse_staff_never_get_customer_details(self):
		item = self.item()
		batch = self.batch(item, qty=20)
		customer = self.customer("Secret Shop", fdirt_phone="600-9999", fdirt_address="9 Hidden Rd")
		self.dispatch(self.order(item, 3, customer=customer), batch, 3)
		self.order(item, 4, customer=customer)
		self.flag(batch)
		with self.as_role(W):
			for doctype in ("Customer", "Sales Order", "Delivery Note"):
				with self.subTest(doctype), self.refused(error=frappe.PermissionError):
					frappe.get_doc(doctype, customer if doctype == "Customer" else frappe.db.get_value(doctype, {"customer": customer})).check_permission("read")
			seen = {
				"trace": recall.trace(batch), "movements": api.movement_history(batch=batch), "dashboard": api.dashboard(), "stock": api.stock_board(text=batch),
				"report": reports.batch_movements({"batch": batch}), "transfers": services.open_transfers(),
			}
			for name, data in seen.items():
				text = frappe.as_json(data)
				for secret in ("Secret Shop", "600-9999", "Hidden Rd", customer):
					self.assertNotIn(secret, text, name)
			self.assertEqual([(r.customer_name, r.qty) for r in seen["trace"].supplied], [("Hidden", 3)])
		with self.as_role(M):
			row = recall.trace(batch).supplied[0]
			self.assertIn("Secret Shop", row.customer_name)
			self.assertIn("600-9999", row.phone)

	def test_fr092_only_a_manager_makes_the_protected_decisions(self):
		batch, other = self.batch(self.item(), qty=20), self.batch(self.item())
		issue, h = self.flag(other), self.hold(batch, 2)
		d = frappe.db.get_value("Transfer Discrepancy", {"transfer": self.transfer(batch, 4, got=3)})
		decisions = {
			"confirm a recall": lambda: recall.decide_issue(issue=issue, decision="Confirm Recall", reason="x", request_id=self.rid()),
			"release stock": lambda: services.close_hold(hold=h, outcome="Release", reason="x", evidence="y", request_id=self.rid()),
			"resolve a transfer": lambda: services.resolve_discrepancy(discrepancy=d, resolution="Lost", reason="x", request_id=self.rid()),
		}
		for name, act in decisions.items():
			for role in (W, O, R, X, A, E):
				with self.subTest(f"{role}: {name}"), self.as_role(role), self.refused("not allowed", error=frappe.PermissionError):
					act()
			with self.as_role(M):
				act()

	def test_fr093_a_refusal_says_so_and_is_kept_for_the_log(self):
		with self.as_role(X), self.refused("You are not allowed to flag a batch", "Ask a manager", error=frappe.PermissionError):
			self.flag("BATCH-0001")
		self.assertEqual(frappe.local.fdirt_denied["action"], "flag")

	def test_fr094_old_and_new_phone_numbers_are_both_kept(self):
		customer = self.customer(fdirt_phone="600-1000")
		with self.as_role(O) as who:
			self.edit("Customer", customer, fdirt_phone="600-2000")
		e = frappe.get_all("Audit Entry", filters={"reference_doctype": "Customer", "reference_name": customer, "action": "Changed"}, fields=["user", "happened_on", "changes"])
		self.assertEqual((len(e), e[0].user, bool(e[0].happened_on), json.loads(e[0].changes)), (1, who, True, [["Phone", "600-1000", "600-2000"]]))
		with patch("fdirt.audit.log", side_effect=OSError("history is full")), self.refused("history is full"):
			self.edit("Customer", customer, fdirt_phone="600-3000")
		self.assertEqual(frappe.db.get_value("Customer", customer, "fdirt_phone"), "600-2000")

	def test_fr095_a_manager_reviews_everything_for_their_location(self):
		item, sup = self.item(), self.supplier()
		here, there = self.receive(item, sup)["name"], self.receive(item, sup, warehouse=LIN)["name"]
		with self.as_role(M, GEO):
			seen = {r.reference_name for r in reports.system_history({})[1]}
			self.assertLessEqual({here, item, sup}, seen)
			self.assertNotIn(there, seen)
			self.assertEqual(reports.system_history({"record_type": "User"})[1], [])  # accounts are for managers of every location
		with self.as_role(M):
			self.assertLessEqual({here, there}, {r.reference_name for r in reports.system_history({})[1]})
		for role in (W, O, R, X, E):
			with self.subTest(role), self.as_role(role), self.refused(error=frappe.PermissionError):
				reports.system_history({})

	def test_fr096_no_role_can_change_or_delete_history(self):
		self.item()
		name = frappe.get_all("Audit Entry", limit=1, order_by="creation desc", pluck="name")[0]
		for role in (*access.ROLES, None):
			frappe.set_user(self.user(role) if role else "Administrator")
			with self.subTest(f"{role} edit"), self.refused():
				self.edit("Audit Entry", name, summary="Nothing")
			with self.subTest(f"{role} delete"), self.refused():
				frappe.delete_doc("Audit Entry", name, force=True)
			frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("Audit Entry", name))


__all__ = ["audit"]
