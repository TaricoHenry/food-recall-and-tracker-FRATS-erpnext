"""FR-024 to FR-042 and Test Case 2."""

import frappe
from frappe.utils import add_days, today

from fdirt.tests.base import BER, GEO, LIN, NAM, Case, orders, services, stock

TRANSIT = "Goods In Transit - GFD"


class Transfers(Case):
	def test_tc2_stock_reconciles_with_movements(self):
		item, sup = self.item(uom="Unit", name="Frozen chicken breast"), self.supplier("Feel Good Farms Ltd")
		batch = self.batch(item, sup, "FC-004", 50)
		order = self.order(item, 1)  # ORD-006 exists; it doesn't move stock
		self.assertEqual(self.figures(batch), (50, 0, 0, 50))
		self.assertEqual([(m.kind, m.qty) for m in stock.movements(batch)], [("Receipt", 50)])
		self.transfer(batch, 20, GEO, BER)
		self.assertEqual(self.figures(batch), (30, 20, 0, 50))
		second = self.transfer(batch, 10, GEO, BER, got=7)
		self.assertEqual(self.figures(batch), (20, 27, 3, 50))
		self.assertEqual([(m.kind, m.qty) for m in stock.movements(batch)], [("Receipt", 50), ("Transfer Sent", 20), ("Transfer Received", 20), ("Transfer Sent", 10), ("Transfer Received", 7)])
		for place, want in ((GEO, 20), (BER, 27)):
			self.assertEqual(sum(m.change for m in stock.movements(batch, warehouse=place)), want)
		self.assertTrue(frappe.db.exists("Transfer Discrepancy", {"transfer": second, "qty_missing": 3, "status": "Open"}))
		# The other movement kinds the test names: dispatch and an approved adjustment.
		self.dispatch(order, batch, 1)
		a = services.request_adjustment(batch=batch, warehouse=GEO, qty_change=-2, reason="Count", request_id=self.rid())["name"]
		self.assertEqual(self.figures(batch), (19, 27, 3, 49))
		services.decide_adjustment(adjustment=a, approve=1, request_id=self.rid())
		self.assertEqual(self.figures(batch), (17, 27, 3, 47))

	def figures(self, batch):
		q = stock.on_hand([batch])
		return q.get((batch, GEO), 0), q.get((batch, BER), 0), q.get((batch, TRANSIT), 0), sum(q.values())

	def test_fr027_028_in_transit_stock_is_not_available(self):
		batch = self.batch(self.item(), qty=10)
		self.transfer(batch, 4, got=False)
		self.assertEqual((self.at(batch)["available"], self.at(batch, LIN)["available"], self.at(batch, TRANSIT)["available"]), (6, 0, 0))
		self.assertEqual(self.at(batch, TRANSIT)["status"], "In Transit")

	def test_fr026_refuses_more_than_is_free(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		with self.refused("only 10", "11"):
			self.transfer(batch, 11)
		self.order(item, 7)
		with self.refused("Only 3", "7 reserved"):
			self.transfer(batch, 4)
		with self.refused("different location"):
			self.transfer(batch, 1, GEO, GEO)

	def test_confirming_too_much_or_twice(self):
		batch = self.batch(self.item(), qty=10)
		t = self.transfer(batch, 4, got=False)
		with self.refused("Only 4"):
			services.confirm_transfer(transfer=t, qty=5, request_id=self.rid())
		rid = self.rid()
		services.confirm_transfer(transfer=t, qty=4, request_id=rid)
		self.assertTrue(services.confirm_transfer(transfer=t, qty=4, request_id=rid)["duplicate"])
		with self.refused("nothing left"):
			services.confirm_transfer(transfer=t, qty=1, request_id=self.rid())
		self.assertEqual(self.have(batch, LIN), 4)

	def test_fr029_every_discrepancy_outcome(self):
		for outcome, want in (("Arrived Late", (6, 4, 0, 4)), ("Returned to Source", (7, 3, 0, 3)), ("Damaged", (6, 4, 0, 3)), ("Lost", (6, 3, 0, 3))):
			with self.subTest(outcome):
				batch = self.batch(self.item(), qty=10)
				t = self.transfer(batch, 4, got=3)
				d = frappe.db.get_value("Transfer Discrepancy", {"transfer": t})
				with self.as_role("GFD Warehouse Staff"), self.refused("not allowed"):
					services.resolve_discrepancy(discrepancy=d, resolution=outcome, reason="r", request_id=self.rid())
				with self.refused("Reason"):
					services.resolve_discrepancy(discrepancy=d, resolution=outcome, reason=" ", request_id=self.rid())
				with self.as_role("GFD Manager"):
					services.resolve_discrepancy(discrepancy=d, resolution=outcome, reason="Checked", request_id=self.rid())
				self.assertEqual((self.have(batch), self.have(batch, LIN), self.have(batch, TRANSIT), self.at(batch, LIN)["available"]), want)
				self.assertFalse([x for x in services.open_transfers() if x.name == t])
				with self.refused("already resolved"):
					services.resolve_discrepancy(discrepancy=d, resolution=outcome, reason="r", request_id=self.rid())

	def test_fr034_moving_held_stock_needs_a_manager_and_keeps_the_hold(self):
		batch = self.batch(self.item(), qty=10)
		services.hold_stock(batch=batch, warehouse=GEO, hold_type="Quarantined", reason="Check", request_id=self.rid())
		args = dict(batch=batch, from_warehouse=GEO, to_warehouse=LIN, qty=10)
		with self.as_role("GFD Warehouse Staff"), self.refused("not allowed"):
			services.send_transfer(**args, reason="Cold room", request_id=self.rid())
		with self.refused("Enter a reason"):
			services.send_transfer(**args, request_id=self.rid())
		with self.as_role("GFD Manager"):
			sent = services.send_transfer(**args, reason="Cold room", request_id=self.rid())["name"]
			services.confirm_transfer(transfer=sent, qty=10, request_id=self.rid())
		self.assertEqual((self.at(batch, LIN)["status"], self.at(batch, LIN)["available"], self.at(batch, LIN)["on_hand"]), ("On Hold", 0, 10))

	def test_flagged_batch_moves_and_stays_held(self):
		batch = self.batch(self.item(), qty=10)
		self.flag(batch)
		sent = services.send_transfer(batch=batch, from_warehouse=GEO, to_warehouse=LIN, qty=4, reason="Isolate", request_id=self.rid())["name"]
		services.confirm_transfer(transfer=sent, qty=4, request_id=self.rid())
		self.assertEqual((self.at(batch, LIN)["status"], self.at(batch, LIN)["available"]), ("On Hold", 0))

	def test_recalled_batch_does_not_move(self):
		batch = self.batch(self.item())
		self.confirm(batch)
		with self.refused("Recalled"):
			services.send_transfer(batch=batch, from_warehouse=GEO, to_warehouse=LIN, qty=1, reason="x", request_id=self.rid())

	def test_recall_during_transit_can_still_be_received(self):
		batch = self.batch(self.item(), qty=10)
		t = self.transfer(batch, 4, got=False)
		self.confirm(batch)
		services.confirm_transfer(transfer=t, qty=4, request_id=self.rid())
		self.assertEqual((self.at(batch, LIN)["on_hand"], self.at(batch, LIN)["status"]), (4, "Recalled"))

	def test_expired_batch_can_be_moved_and_disposed(self):
		batch = self.batch(self.item(), qty=10, expiry_date=add_days(today(), -1))
		with self.refused():
			self.transfer(batch, 4)
		services.remove_stock(batch=batch, warehouse=GEO, qty=10, outcome="Dispose", reason="Expired", request_id=self.rid())
		self.assertEqual(self.have(batch), 0)
		self.assertEqual([m.kind for m in stock.movements(batch)], ["Receipt", "Disposed"])


class Adjustments(Case):
	def ask(self, batch, change, **k):
		return services.request_adjustment(batch=batch, warehouse=GEO, qty_change=change, reason="Count", request_id=self.rid(), **k)["name"]

	def test_fr030_036_only_a_manager_applies_it(self):
		batch = self.batch(self.item(), qty=10)
		with self.as_role("GFD Warehouse Staff", GEO) as staff:
			a = self.ask(batch, -3)
			self.assertEqual(self.have(batch), 10)
			with self.refused("not allowed"):
				services.decide_adjustment(adjustment=a, approve=1, request_id=self.rid())
		with self.as_role("GFD Manager", GEO) as boss:
			services.decide_adjustment(adjustment=a, approve=1, request_id=self.rid())
		self.assertEqual(self.have(batch), 7)
		doc = frappe.get_doc("Stock Adjustment", a)
		self.assertEqual((doc.entered_by, doc.approved_by, doc.status, doc.qty_change), (staff, boss, "Approved", -3))
		with self.refused("already approved"):
			services.decide_adjustment(adjustment=a, approve=1, request_id=self.rid())

	def test_rejected_adjustment_changes_nothing(self):
		batch = self.batch(self.item(), qty=10)
		a = self.ask(batch, 5)
		with self.refused("Note"):
			services.decide_adjustment(adjustment=a, approve=0, request_id=self.rid())
		services.decide_adjustment(adjustment=a, approve=0, note="Recount", request_id=self.rid())
		self.assertEqual(self.have(batch), 10)

	def test_fr031_never_below_zero(self):
		batch = self.batch(self.item(), qty=10)
		with self.refused("only 10"):
			self.ask(batch, -11)
		first, second = self.ask(batch, -6), self.ask(batch, -6)
		services.decide_adjustment(adjustment=first, approve=1, request_id=self.rid())
		with self.refused("only 4"):
			services.decide_adjustment(adjustment=second, approve=1, request_id=self.rid())
		self.assertEqual(self.have(batch), 4)

	def test_increase_and_effect_on_reservations(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		services.decide_adjustment(adjustment=self.ask(batch, 2), approve=1, request_id=self.rid())
		self.assertEqual(self.have(batch), 12)
		order = self.order(item, 12)
		services.decide_adjustment(adjustment=self.ask(batch, -5), approve=1, request_id=self.rid())
		self.assertEqual((self.at(batch)["on_hand"], self.at(batch)["reserved"]), (7, 7))
		self.assertEqual(self.line(order)["unallocated"], 5)

	def test_adjusting_an_expired_batch(self):
		batch = self.batch(self.item(), qty=10, expiry_date=add_days(today(), -1))
		services.decide_adjustment(adjustment=self.ask(batch, 2), approve=1, request_id=self.rid())
		services.decide_adjustment(adjustment=self.ask(batch, -5), approve=1, request_id=self.rid())
		self.assertEqual(self.have(batch), 7)


class Holds(Case):
	def hold(self, batch, qty=None, kind="Damaged"):
		return services.hold_stock(batch=batch, warehouse=GEO, qty=qty, hold_type=kind, reason="Dented", request_id=self.rid())["name"]

	def test_fr032_033_total_stays_available_falls(self):
		batch = self.batch(self.item(), qty=10)
		h = self.hold(batch, 3)
		self.assertEqual(self.at(batch), {"on_hand": 10, "held": 3, "reserved": 0, "available": 7, "status": "Available"})
		with self.refused("Only 7"):
			self.hold(batch, 8)
		services.close_hold(hold=h, outcome="Dispose", reason="Burst", evidence="Photo 1", request_id=self.rid())
		self.assertEqual((self.at(batch)["on_hand"], self.at(batch)["available"]), (7, 7))

	def test_fr035_054_release_needs_manager_reason_and_evidence(self):
		batch = self.batch(self.item(), qty=10)
		h = self.hold(batch)
		self.assertEqual(self.at(batch)["status"], "On Hold")
		with self.as_role("GFD Warehouse Staff"), self.refused("not allowed"):
			services.close_hold(hold=h, outcome="Release", reason="ok", evidence="ok", request_id=self.rid())
		with self.refused("Evidence"):
			services.close_hold(hold=h, outcome="Release", reason="ok", request_id=self.rid())
		with self.as_role("GFD Manager"):
			services.close_hold(hold=h, outcome="Release", reason="Fine", evidence="Lab 7", request_id=self.rid())
		self.assertEqual(self.at(batch)["available"], 10)

	def test_release_is_refused_while_the_batch_is_flagged(self):
		batch = self.batch(self.item(), qty=10)
		h = self.hold(batch)
		self.flag(batch)
		with self.refused("can't be released"):
			services.close_hold(hold=h, outcome="Release", reason="ok", evidence="ok", request_id=self.rid())

	def test_disposal_needs_blocked_stock(self):
		batch = self.batch(self.item(), qty=10)
		with self.refused("Withhold it first"):
			services.remove_stock(batch=batch, warehouse=GEO, qty=1, outcome="Dispose", reason="x", request_id=self.rid())
		self.confirm(batch)
		services.remove_stock(batch=batch, warehouse=GEO, qty=4, outcome="Return to Supplier", reason="Recall", request_id=self.rid())
		self.assertEqual((self.have(batch), stock.movements(batch)[-1].kind), (6, "Returned to Supplier"))


class Integrity(Case):
	def test_fr040_repeats_are_recorded_once(self):
		item, sup, rid = self.item(), self.supplier(), self.rid()
		args = dict(code="K", qty=5, request_id=rid, delivery_reference="D1")
		first, again = self.receive(item, sup, **args), self.receive(item, sup, **args)
		self.assertEqual((again["duplicate"], again["name"], self.have(first["batch"])), (True, first["name"], 5))
		with self.refused("already used"):
			services.hold_stock(batch=first["batch"], warehouse=GEO, hold_type="Damaged", reason="x", request_id=rid)
		with self.refused("no ID"):
			self.receive(item, sup, request_id=None)

	def test_fr024_025_views_by_place_and_product(self):
		from fdirt import api

		item = self.item()
		batch = self.batch(item, qty=10)
		self.transfer(batch, 4)
		rows = [r for r in api.stock_board(text=self.n)["rows"] if r["batch"] == batch]
		self.assertEqual({r["warehouse"]: r["on_hand"] for r in rows}, {GEO: 6, LIN: 4})
		self.assertEqual({r["on_hand"] for r in api.stock_board(warehouse=LIN, text=self.n)["rows"]}, {4})

	def test_stock_can_not_be_moved_around_the_rules(self):
		item = self.item()
		batch = self.batch(item)
		tries = (
			{"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "purpose": "Material Issue", "items": [{"item_code": item, "qty": 1, "s_warehouse": GEO, "batch_no": batch}]},
			{"doctype": "Stock Reconciliation", "purpose": "Stock Reconciliation", "items": [{"item_code": item, "warehouse": GEO, "qty": 99, "batch_no": batch}]},
			{"doctype": "Delivery Note", "customer": self.customer(), "items": [{"item_code": item, "qty": 1, "warehouse": GEO, "batch_no": batch}]},
			{"doctype": "Purchase Receipt", "supplier": self.supplier(), "items": [{"item_code": item, "qty": 1, "warehouse": GEO}]},
			{"doctype": "Sales Invoice", "customer": self.customer(), "update_stock": 1, "items": [{"item_code": item, "qty": 1, "warehouse": GEO}]},
		)
		for t in tries:
			with self.subTest(t["doctype"]), self.refused("Stock can only be changed"):
				frappe.get_doc({"company": stock.company(), **t}).insert()
		with self.refused("Stock can only be changed"):
			frappe.get_doc({"doctype": "Stock Ledger Entry", "item_code": item, "warehouse": GEO, "actual_qty": 5}).insert()

	def test_fr037_096_movements_can_not_be_changed(self):
		batch = self.batch(self.item())
		receipt = stock.movements(batch)[0].voucher_no
		doc = frappe.get_doc("Purchase Receipt", receipt)
		with self.refused("can't be cancelled"):
			doc.cancel()
		sle = frappe.db.get_value("Stock Ledger Entry", {"voucher_no": receipt})
		for sql in ("update `tabStock Ledger Entry` set actual_qty = 99 where name = %s", "delete from `tabStock Ledger Entry` where name = %s"):
			with self.refused("History can not be changed"):
				frappe.db.sql(sql, sle)
		with self.refused("History can not be changed"):
			frappe.db.sql("update `tabSerial and Batch Entry` set qty = 99 where batch_no = %s and docstatus = 1", batch)

	def test_erpnext_bin_agrees_with_the_ledger(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		self.transfer(batch, 4)
		order = self.order(item, 3)
		self.dispatch(order, batch, 2)
		for w, want in ((GEO, 4), (LIN, 4)):
			self.assertEqual((frappe.db.get_value("Bin", {"item_code": item, "warehouse": w}, "actual_qty"), self.have(batch, w)), (want, want))


__all__ = ["Adjustments", "Holds", "Integrity", "NAM", "Transfers", "orders"]
