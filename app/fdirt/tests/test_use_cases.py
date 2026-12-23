"""Every use case flow: UC-01 to UC-09 in the SRS, with their A flows, and the E flows of the seven design tables.

Each test signs in as the people in the use case and goes through its steps. The business rules are at the end.
"""

import json
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.desk.search import search_link
from frappe.utils import add_days, today

from fdirt import access, api, reports
from fdirt.setup import legacy
from fdirt.tests.base import BER, FAR, GEO, LIN, NAM, Case, orders, recall, services, stock

W, O, R, M, X, A = access.WAREHOUSE, access.ORDERS, access.RECALL, access.MANAGER, access.EXECUTIVE, access.ADMIN
TRANSIT = "Goods In Transit - GFD"
KEPT = ("Item", "Supplier", "Customer", "Batch", "Purchase Receipt", "Delivery Note", "Stock Entry", "Sales Order", "Stock Reservation Entry", "Stock Ledger Entry", "Batch Issue", "Recall Reversal", "Stock Hold", "Stock Adjustment", "Transfer Discrepancy", "Recall Report", "Investigation Note", "Audit Entry", "Processed Request")


class Flow(Case):
	def everything(self):
		"""Counts and balances: if a failed step changed anything, this differs."""
		orders_now = frappe.db.sql("select o.name, o.fdirt_status, i.qty, i.fdirt_reserved, i.fdirt_dispatched from `tabSales Order` o join `tabSales Order Item` i on i.parent = o.name order by i.name")
		batches = frappe.db.sql("select name, fdirt_status, expiry_date from tabBatch order by name")
		return {d: frappe.db.count(d) for d in KEPT}, stock.on_hand(), stock.reserved(), orders_now, batches

	@contextmanager
	def fails(self, target):
		"""The database gives up at this point. The person must see it, and nothing may be left behind."""
		before = self.everything()
		with patch(target, side_effect=OSError("disk full")), self.refused("disk full"):
			yield
		self.assertEqual(self.everything(), before)

	@contextmanager
	def nothing_changes(self):
		before = self.everything()
		yield
		self.assertEqual(self.everything(), before)

	def pick(self, doctype, text):
		return [r["value"] for r in search_link(doctype, text, filters={"disabled": 0}, page_length=50)]

	def hold(self, batch, qty=None, warehouse=GEO, kind="Quarantined", reason="Check"):
		return services.hold_stock(batch=batch, warehouse=warehouse, qty=qty, hold_type=kind, reason=reason, request_id=self.rid())["name"]

	def decide(self, issue, decision="Confirm Recall", **extra):
		return recall.decide_issue(**{"issue": issue, "decision": decision, "reason": "Lab result", "evidence": "Lab 7", "request_id": self.rid(), **extra})


class UC01_ManageRecords(Flow):
	def test_uc01_main_create_change_and_find(self):
		sku = f"NEW-{self.n}"
		with self.as_role(M):
			frappe.get_doc({"doctype": "Item", "item_code": sku, "item_name": f"Peanut butter {self.n}", "stock_uom": "Case", "fdirt_storage_notes": "Cool"}).insert()
			sup = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"Nutty {self.n}"}).insert().name
			self.assertEqual((self.pick("Item", f"nut butter {self.n}"), self.pick("Supplier", f"utty {self.n}")), ([sku], [sup]))
			doc = frappe.get_doc("Item", sku)
			doc.fdirt_storage_notes = "Cool and dry"
			doc.save()
			self.assertEqual(frappe.get_doc("Item", sku).fdirt_storage_notes, "Cool and dry")
			frappe.delete_doc("Item", sku)  # never used, so it may go
		self.assertEqual(self.pick("Item", sku), [])

	def test_uc01_a1_missing_information_is_named(self):
		with self.nothing_changes():
			with self.refused("Product name"):
				frappe.get_doc({"doctype": "Item", "item_code": f"X-{self.n}", "item_name": "", "stock_uom": "Case"}).insert()
			with self.refused("upplier"):
				frappe.get_doc({"doctype": "Supplier", "supplier_name": " "}).insert()

	def test_uc01_a2_a_failed_save_keeps_the_old_record(self):
		item = self.item(name="Oats")
		with self.fails("fdirt.audit.log"):
			doc = frappe.get_doc("Item", item)
			doc.item_name = "Barley"
			doc.save()
		self.assertEqual(frappe.db.get_value("Item", item, "item_name"), f"Oats {self.n}")

	def test_uc01_a3_a_used_record_can_not_be_deleted(self):
		item, sup, customer = self.item(), self.supplier(), self.customer()
		self.batch(item, sup)
		self.order(item, 1, customer=customer)
		for doctype, name in (("Item", item), ("Supplier", sup), ("Customer", customer)):
			with self.subTest(doctype), self.as_role(M), self.refused(error=frappe.LinkExistsError):
				frappe.delete_doc(doctype, name)

	def test_uc01_a4_duplicate_sku_shows_the_first_product(self):
		sku = self.item(name="Split peas")
		with self.nothing_changes(), self.refused(sku, f"Split peas {self.n}"):
			frappe.get_doc({"doctype": "Item", "item_code": sku, "item_name": "Again", "stock_uom": "Case"}).insert()


class UC02_ReceiveDelivery(Flow):
	def test_uc02_main_receive_a_new_and_then_a_known_batch(self):
		item, sup = self.item(), self.supplier()
		with self.as_role(W, LIN) as who:
			first = self.receive(item, sup, "007", 12, LIN)
			second = self.receive(item, sup, "007", 5, LIN)
			self.assertEqual((first["new_batch"], second["new_batch"], first["batch"]), (True, False, second["batch"]))
			t = recall.trace(first["batch"])
		self.assertEqual((t.batch.code, t.total_on_hand, [r.qty for r in t.receipts], [(m.kind, m.qty) for m in t.movements]), ("007", 17, [12, 5], [("Receipt", 12), ("Receipt", 5)]))
		self.assertEqual({r.user for r in t.receipts}, {who})

	def test_uc02_a1_table1_e1_missing_data_is_named(self):
		item = self.item()
		with self.nothing_changes():
			for field, label in (("supplier", "Supplier"), ("supplier_batch_code", "Batch code"), ("warehouse", "Location"), ("received_date", "Received date"), ("uom", "Unit"), ("delivery_reference", "Delivery reference")):
				with self.subTest(field), self.refused("Missing", label):
					services.receive_delivery(**{**dict(supplier="S", item=item, supplier_batch_code="K", qty=1, uom="Case", warehouse=GEO, received_date=today(), delivery_reference="D"), field: None}, request_id=self.rid())

	def test_uc02_table1_e2_bad_quantities(self):
		item, sup = self.item(), self.supplier()
		with self.nothing_changes():
			for bad in (0, -1, "many"):
				with self.subTest(bad), self.refused("Quantity"):
					self.receive(item, sup, qty=bad)

	def test_uc02_table1_e3_no_expiry_date_is_saved_on_hold(self):
		with self.as_role(W):
			batch = self.receive(self.made(self.item), self.made(self.supplier), expiry_date=None)["batch"]
			self.assertEqual((self.have(batch), self.at(batch)["status"]), (10, "On Hold"))
		with self.as_role(M):
			self.assertIn(batch, [r["batch"] for r in api.dashboard()["corrections"]])

	def made(self, make):
		me = frappe.session.user
		frappe.set_user("Administrator")
		try:
			return make()
		finally:
			frappe.set_user(me)

	def test_uc02_table1_e4_a_short_delivery_counts_only_what_came(self):
		r = self.receive(self.item(), qty=8, expected_qty=10)
		row = next(x for x in reports.deliveries_received({"only_differences": 1})[1] if x.receipt == r["name"])
		self.assertEqual((self.have(r["batch"]), row.qty, row.expected, row.difference), (8, 8, 10, 2))

	def test_uc02_a2_a_repeated_delivery_is_questioned(self):
		item, sup = self.item(), self.supplier()
		self.receive(item, sup, "K", delivery_reference="DEL-1")
		with self.nothing_changes():
			with self.refused("already recorded"):
				self.receive(item, sup, "K", delivery_reference="DEL-1")
			with self.refused("already has expiry date"):
				self.receive(item, sup, "K", expiry_date="2029-02-02")

	def test_uc02_a3_table1_e5_a_failed_save_adds_nothing(self):
		item, sup = self.item(), self.supplier()
		for step in ("fdirt.services._submit", "fdirt.services.refresh_batch", "fdirt.audit.log", "fdirt.services.finish"):
			with self.subTest(step), self.fails(step):
				self.receive(item, sup)
		self.assertEqual(recall.search_batches(item), [])


class UC03_ManageInventory(Flow):
	def test_uc03_main_view_transfer_adjust_isolate_and_review(self):
		batch = self.batch(self.item(), qty=40)
		with self.as_role(W, GEO):
			self.assertEqual([r["on_hand"] for r in api.stock_board(warehouse=GEO, text=batch)["rows"]], [40])
			sent = self.transfer(batch, 10, got=False)
			adj = services.request_adjustment(batch=batch, warehouse=GEO, qty_change=-2, reason="Burst", request_id=self.rid())["name"]
			self.hold(batch, 5)
		with self.as_role(W, LIN):
			services.confirm_transfer(transfer=sent, qty=10, request_id=self.rid())
		with self.as_role(M):
			services.decide_adjustment(adjustment=adj, approve=1, request_id=self.rid())
		with self.as_role(W, GEO):
			rows = {r["location"]: (r["on_hand"], r["held"], r["available"]) for r in api.stock_board(text=batch)["rows"]}
			self.assertEqual(rows, {"Georgetown": (28, 5, 23), "Linden": (10, 0, 10)})
			self.assertEqual([m.kind for m in api.movement_history(batch=batch)], ["Receipt", "Transfer Sent", "Transfer Received", "Adjustment"])

	def test_uc03_a1_unknown_batch_or_place(self):
		batch = self.batch(self.item())
		for act, words in (
			(lambda: self.transfer("BATCH-NONE", 1), "No batch was found"), (lambda: self.hold("BATCH-NONE"), "No batch was found"),
			(lambda: self.hold(batch, warehouse="Nowhere"), "not found"), (lambda: self.transfer(batch, 1, target="Nowhere"), "not found"),
		):
			with self.nothing_changes(), self.refused(words):
				act()
		self.assertEqual(api.stock_board(text="no such thing")["rows"], [])

	def test_uc03_a2_more_than_there_is_shows_both_figures(self):
		batch = self.batch(self.item(), qty=5)
		with self.nothing_changes():
			with self.refused("only 5", "asked for 8"):
				self.transfer(batch, 8)
			with self.refused("only 5", "down by 8"):
				services.request_adjustment(batch=batch, warehouse=GEO, qty_change=-8, reason="x", request_id=self.rid())

	def test_uc03_a3_a_missing_reason_is_asked_for(self):
		batch = self.batch(self.item())
		with self.nothing_changes():
			with self.refused("Reason"):
				services.request_adjustment(batch=batch, warehouse=GEO, qty_change=-1, reason=" ", request_id=self.rid())
			with self.refused("Reason"):
				self.hold(batch, reason="")

	def test_uc03_a4_a_transfer_difference_stays_open_for_a_manager(self):
		batch = self.batch(self.item())
		sent = self.transfer(batch, 6, got=4)
		d = frappe.db.get_value("Transfer Discrepancy", {"transfer": sent})
		with self.as_role(W, LIN):
			self.assertIn(d, [x["name"] for x in api.dashboard()["discrepancies"]])
			with self.refused("not allowed"):
				services.confirm_transfer(transfer=sent, qty=2, request_id=self.rid())
		with self.as_role(M):
			services.resolve_discrepancy(discrepancy=d, resolution="Arrived Late", reason="Second truck", request_id=self.rid())
			self.assertNotIn(d, [x["name"] for x in api.dashboard()["discrepancies"]])
		self.assertEqual(self.have(batch, LIN), 6)

	def test_uc03_a5_an_adjustment_waits_for_approval(self):
		batch = self.batch(self.item())
		with self.as_role(W):
			a = services.request_adjustment(batch=batch, warehouse=GEO, qty_change=-4, reason="x", request_id=self.rid())
		self.assertIn("not changed yet", a["message"])
		self.assertEqual(self.have(batch), 10)
		self.assertIn(a["name"], [x["name"] for x in api.dashboard()["adjustments"]])

	def test_uc03_a6_stock_in_transit_can_not_be_sold(self):
		item = self.item()
		batch = self.batch(item)
		self.transfer(batch, 10, got=False)
		for place in (GEO, LIN):
			with self.subTest(place), self.refused("not available"):
				self.order(item, 1, place)

	def test_uc03_a7_quarantine_is_released_only_with_reason_and_evidence(self):
		batch = self.batch(self.item())
		h = self.hold(batch)
		good = dict(hold=h, outcome="Release", reason="Clean", evidence="Lab 1")
		with self.nothing_changes():
			with self.as_role_kept(W), self.refused("not allowed"):
				services.close_hold(**good, request_id=self.rid())
			for field in ("reason", "evidence"):
				with self.refused("Missing"):
					services.close_hold(**{**good, field: None}, request_id=self.rid())
		with self.as_role(M):
			services.close_hold(**good, request_id=self.rid())
		self.assertEqual(self.at(batch)["available"], 10)

	def as_role_kept(self, role):
		"""Making a user writes history, so undo that part too."""
		case = self

		@contextmanager
		def cm():
			frappe.db.savepoint("someone")
			with case.as_role(role):
				yield
			frappe.db.rollback(save_point="someone")

		return cm()

	def test_uc03_failed_saves_keep_the_old_stock(self):
		batch = self.batch(self.item())
		sent = self.transfer(batch, 4, got=False)
		a = services.request_adjustment(batch=batch, warehouse=GEO, qty_change=-1, reason="x", request_id=self.rid())["name"]
		h = self.hold(batch, 1)
		for name, act in (
			("send", lambda: self.transfer(batch, 1)), ("confirm", lambda: services.confirm_transfer(transfer=sent, qty=3, request_id=self.rid())),
			("adjust", lambda: services.decide_adjustment(adjustment=a, approve=1, request_id=self.rid())),
			("dispose", lambda: services.close_hold(hold=h, outcome="Dispose", reason="x", evidence="y", request_id=self.rid())),
		):
			with self.subTest(name), self.fails("fdirt.services.finish"):
				act()


class UC04_CustomerOrders(Flow):
	def test_uc04_main_draft_confirm_and_see_the_figures(self):
		item = self.item()
		batch, customer = self.batch(item, qty=20), self.customer()
		with self.as_role(O):
			order = self.order(item, 8, customer=customer, submit=False)
			self.assertEqual((self.status(order), self.at(batch)["reserved"]), ("Draft", 0))
			order.submit()
			v = api.order_view(order.name)
		line = v["lines"][0]
		self.assertEqual((self.status(order), line["ordered"], line["reserved"], line["unallocated"], line["dispatched"], line["outstanding"]), ("Pending", 8, 8, 0, 0, 8))
		self.assertEqual([(r.batch, r.qty) for r in v["reservations"]], [(batch, 8)])

	def test_uc04_a1_table2_e1_nothing_in_stock_is_refused_and_named(self):
		item = self.item(name="Ghee")
		self.batch(item, warehouse=LIN)
		order = self.order(item, 3, submit=False)
		with self.nothing_changes(), self.refused(f"Ghee {self.n}", "not available at Georgetown", "asked for 3"):
			order.submit()

	def test_uc04_a2_table2_e2_missing_details_are_named(self):
		item, customer = self.item(), self.customer()
		self.batch(item)
		good = {"doctype": "Sales Order", "customer": customer, "transaction_date": today(), "delivery_date": add_days(today(), 2), "set_warehouse": GEO, "items": [{"item_code": item, "qty": 1}]}
		for field, words in (("customer", "Customer"), ("delivery_date", "Requested delivery date"), ("items", "Product line"), ("set_warehouse", "Location")):
			with self.subTest(field), self.nothing_changes(), self.refused(words):
				frappe.get_doc({k: v for k, v in good.items() if k != field}).insert()
		for field in ("customer", "items"):
			wrong = {"customer": "CUST-NONE", "items": [{"item_code": "SKU-NONE", "qty": 1}]}
			with self.subTest(f"unknown {field}"), self.nothing_changes(), self.refused():
				frappe.get_doc({**good, field: wrong[field]}).insert()

	def test_uc04_a3_table2_e7_dispatch_limits_later_changes(self):
		item = self.item()
		batch = self.batch(item, qty=20)
		order = self.order(item, 10)
		note = self.dispatch(order, batch, 4)["name"]
		with self.refused("4 has already been dispatched"):
			orders.change_quantity(order=order.name, line=order.items[0].name, qty=3)
		for act in (lambda: frappe.get_doc("Sales Order", order.name).cancel(), lambda: frappe.delete_doc("Sales Order", order.name), lambda: frappe.get_doc("Delivery Note", note).cancel(), lambda: frappe.delete_doc("Delivery Note", note)):
			with self.nothing_changes(), self.refused():
				act()

	def test_uc04_a4_table2_e5_a_draft_reserves_nothing(self):
		item = self.item()
		batch = self.batch(item)
		order = self.order(item, 5, submit=False)
		self.assertEqual((self.booked(order), self.at(batch)["available"]), ({}, 10))
		frappe.delete_doc("Sales Order", order.name)  # a draft may be thrown away

	def test_uc04_a5_table2_e3_part_of_a_line_is_reserved(self):
		item = self.item()
		self.batch(item, qty=6)
		order = self.order(item, 10)
		self.assertEqual((self.line(order)["reserved"], self.line(order)["unallocated"]), (6, 4))
		self.batch(item, qty=9)
		with self.as_role(O):
			self.assertEqual(orders.reallocate(order=order.name)["unallocated"], 0)

	def test_uc04_a6_table2_e4_no_double_reservation(self):
		item = self.item()
		batch = self.batch(item)
		self.order(item, 10)
		with self.refused("not available"):
			self.order(item, 1)
		self.assertEqual(self.at(batch)["reserved"], 10)

	def test_uc04_a7_a8_table2_e6_cancel_and_reduce_free_stock(self):
		item = self.item()
		batch = self.batch(item)
		order = self.order(item, 9)
		orders.change_quantity(order=order.name, line=order.items[0].name, qty=4)
		self.assertEqual(self.at(batch)["available"], 6)
		frappe.get_doc("Sales Order", order.name).cancel()
		self.assertEqual((self.at(batch)["available"], self.status(order)), (10, "Cancelled"))

	def test_uc04_a9_a_return_is_quarantined_for_a_manager(self):
		item = self.item()
		batch = self.batch(item)
		note = self.dispatch(self.order(item, 5), batch, 5)["name"]
		line = frappe.get_doc("Delivery Note", note).items[0].name
		with self.as_role(O):
			orders.record_return(delivery_note=note, lines=json.dumps([{"line": line, "qty": 3}]), reason="Damaged box", request_id=self.rid())
		self.assertEqual((self.at(batch)["on_hand"], self.at(batch)["held"], self.at(batch)["available"]), (8, 3, 5))
		with self.refused("Only 5"):
			orders.record_return(delivery_note=note, lines=json.dumps([{"line": line, "qty": 3}]), reason="Again", request_id=self.rid())

	def test_uc04_failed_confirmation_reserves_nothing(self):
		item = self.item()
		self.batch(item)
		order = self.order(item, 4, submit=False)
		with self.fails("fdirt.orders.refresh_order"):
			order.submit()


class UC05_Dispatch(Flow):
	def test_uc05_main_suggest_send_and_update_together(self):
		item = self.item()
		late, early = self.batch(item, expiry_date="2028-01-01"), self.batch(item, expiry_date="2027-02-01")
		order = self.order(item, 14)
		with self.as_role(O) as who:
			line = orders.dispatch_options(order.name)["lines"][0]
			self.assertEqual([(b["batch"], b["suggested"]) for b in line["batches"]], [(early, 10), (late, 4)])
			r = orders.dispatch_order(order=order.name, request_id=self.rid(), lines=json.dumps([{"line": line["line"], "batch": b["batch"], "warehouse": GEO, "qty": b["suggested"]} for b in line["batches"]]))
		doc = frappe.get_doc("Delivery Note", r["name"])
		self.assertEqual(({(i.batch_no, i.warehouse, i.qty) for i in doc.items}, str(doc.posting_date), doc.owner), ({(early, GEO, 10), (late, GEO, 4)}, today(), who))
		self.assertEqual((self.have(early), self.have(late), self.status(order), self.booked(order), r["order_status"]), (0, 6, "Fully Dispatched", {}, "Fully Dispatched"))
		self.assertTrue(frappe.db.exists("Audit Entry", {"reference_name": r["name"], "user": who}))

	def ready(self, qty=10, **dates):
		item = self.item()
		batch = self.batch(item, qty=20, **dates)
		return item, batch, self.order(item, qty)

	def test_uc05_table3_e1_finished_and_cancelled_orders_are_refused(self):
		item, batch, order = self.ready()
		self.dispatch(order, batch, 10)
		gone = self.order(item, 2)
		gone.cancel()
		for o in (order, gone, self.order(item, 2, submit=False)):
			with self.nothing_changes(), self.refused("can't be done"):
				self.dispatch(o, batch, 1)

	def test_uc05_a1_a_missing_batch_makes_no_false_link(self):
		_item, _batch, order = self.ready()
		other = self.batch(self.item())
		for batch, words in ((None, "Batch"), ("BATCH-NONE", "No batch was found"), (other, "but the order line is")):
			with self.subTest(words), self.nothing_changes(), self.refused(words):
				self.dispatch(order, batch, 1)

	def test_uc05_a2_a5_table3_e2_blocked_batches_are_named_with_the_cause(self):
		yesterday = add_days(today(), -1)
		for cause, words in (("held", "On Hold"), ("recalled", "Recalled"), ("expiry_date", "expiry date on"), ("fdirt_best_before", "best-before date on")):
			_item, batch, order = self.ready()
			if cause == "held":
				self.hold(batch)
			elif cause == "recalled":
				self.confirm(batch)
			else:
				frappe.db.set_value("Batch", batch, cause, yesterday)
			with self.subTest(cause), self.nothing_changes(), self.refused(batch, words):
				self.dispatch(order, batch, 1)

	def test_uc05_a3_a8_table3_e4_a_shortage_is_shown_and_the_rest_may_go(self):
		item = self.item()
		batch = self.batch(item, qty=5)
		order = self.order(item, 8)
		with self.nothing_changes(), self.refused("only 5", "3 short", "Dispatch 5 now"):
			self.dispatch(order, batch, 8)
		self.dispatch(order, batch, 5)
		self.assertEqual((self.line(order)["dispatched"], self.line(order)["outstanding"]), (5, 3))

	def test_uc05_a4_undated_products_are_suggested_first_in_first_out(self):
		item = self.item(expiry=False)
		new, old = self.batch(item, received_date="2026-12-20"), self.batch(item, received_date="2026-12-02")
		order = self.order(item, 12)
		self.assertEqual([(b["batch"], b["suggested"]) for b in orders.dispatch_options(order.name)["lines"][0]["batches"]], [(old, 10), (new, 2)])

	def test_uc05_a6_table3_e3_an_unusable_reservation_is_flagged_and_replaced(self):
		item, batch, order = self.ready()
		spare = self.batch(item, qty=20, expiry_date="2031-01-01")
		self.hold(batch)
		orders.nightly()
		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "fdirt_reallocate"), 1)
		orders.reallocate(order=order.name)
		self.assertEqual((self.booked(order), frappe.db.get_value("Sales Order", order.name, "fdirt_reallocate")), ({spare: 10}, 0))

	def test_uc05_a7_a_partial_dispatch_keeps_the_balance(self):
		_item, batch, order = self.ready()
		self.dispatch(order, batch, 3)
		self.assertEqual((self.status(order), self.line(order)["outstanding"], self.booked(order)), ("Partially Dispatched", 7, {batch: 7}))

	def test_uc05_table3_e5_the_same_dispatch_twice_counts_once(self):
		_item, batch, order = self.ready()
		rid = self.rid()
		first, again = self.dispatch(order, batch, 4, request_id=rid), self.dispatch(order, batch, 4, request_id=rid)
		self.assertEqual((again["duplicate"], again["name"], self.have(batch)), (True, first["name"], 16))

	def test_uc05_table3_e6_a_failure_at_any_step_undoes_all_of_it(self):
		_item, batch, order = self.ready()
		for step in ("fdirt.orders._submit", "fdirt.orders._restore", "fdirt.orders.refresh_order", "fdirt.orders.finish", "fdirt.audit.log"):
			with self.subTest(step), self.fails(step):
				self.dispatch(order, batch, 4)


class UC06_Recall(Flow):
	def test_uc06_main_flag_review_and_confirm(self):
		item = self.item(name="Corned beef")
		batch = self.batch(item, code=f"CB-{self.n}", qty=20)
		self.transfer(batch, 5, target=BER)
		boss = self.user(M)
		with self.as_role(W, GEO) as staff:
			self.assertEqual([r.name for r in recall.search_batches(f"CB-{self.n}")], [batch])
			self.assertEqual({x.location for x in recall.trace(batch).locations}, {"Georgetown", "Berbice"})
			issue = self.flag(batch, GEO, "Swollen tins")
		self.assertEqual([self.at(batch, w)["status"] for w in (GEO, BER)], ["On Hold", "On Hold"])
		self.assertTrue(frappe.db.exists("Notification Log", {"for_user": boss, "document_name": issue}))
		with self.as_role(M):
			seen = next(x for x in api.dashboard()["issues"] if x.name == issue)
			self.assertEqual((seen.batch, seen.reason, seen.location), (batch, "Swollen tins", "Georgetown"))
			t = recall.trace(batch)
			self.assertEqual((t.issues[0].raised_by, len(t.movements), t.total_on_hand), (staff, 3, 20))
			self.assertIn("confirmed", self.decide(issue)["message"])
			recall.generate_report(batch=batch)
		doc = frappe.get_doc("Batch Issue", issue)
		self.assertEqual((doc.status, doc.decided_by, doc.decision_reason, bool(doc.decided_on)), ("Confirmed Recall", boss, "Lab result", True))
		self.assertTrue(frappe.db.exists("Audit Entry", {"reference_name": issue, "user": boss}))

	def test_uc06_a1_table4_e1_no_batch_no_flag(self):
		self.assertEqual(recall.search_batches("no such batch"), [])
		with self.nothing_changes(), self.refused("No batch was found for BATCH-NONE"):
			self.flag("BATCH-NONE")

	def test_uc06_a2_a5_table4_e2_missing_batch_place_or_reason(self):
		batch = self.batch(self.item())
		for field, label in (("batch", "Batch"), ("warehouse", "Location"), ("reason", "Reason")):
			with self.subTest(field), self.nothing_changes(), self.refused("Missing", label):
				recall.flag_batch(**{**dict(batch=batch, warehouse=GEO, reason="x"), field: ""}, request_id=self.rid())

	def test_uc06_a3_a4_table4_e3_a_failed_hold_is_not_called_complete(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		self.transfer(batch, 4)
		order = self.order(item, 2)
		real = recall.hold_location
		with patch("fdirt.recall.hold_location", lambda i, w, q: real(i, w, q) if w == GEO else 1 / 0):
			issue = self.flag(batch)
			said = self.decide(issue)["message"]
		self.assertIn("NOT complete", said)
		doc = frappe.get_doc("Batch Issue", issue)
		self.assertEqual((doc.status, [x.warehouse for x in doc.locations if x.hold_status == "Failed"]), ("Pending Attention", [LIN]))
		self.assertIn(issue, [x.name for x in api.dashboard()["issues"]])
		with self.refused(batch):
			self.dispatch(order, batch, 1)

	def test_uc06_table4_e4_a_failed_flag_claims_nothing(self):
		batch = self.batch(self.item())
		for step in ("fdirt.recall._apply_holds", "fdirt.recall.finish", "fdirt.audit.log"):
			with self.subTest(step), self.fails(step):
				self.flag(batch)
		self.assertEqual(self.at(batch)["status"], "Available")

	def test_uc06_a6_table5_e1_no_authority_no_decision(self):
		issue, recalled = self.flag(self.batch(self.item())), self.confirm(self.batch(self.item()))
		for role in (W, O, R, X, A):
			with self.subTest(role), self.as_role(role):
				for decision in ("Confirm Recall", "Clear"):
					with self.refused("not allowed to decide a recall"):
						self.decide(issue, decision)
				with self.refused("not allowed to reverse a recall"):
					recall.reverse_recall(issue=recalled, review="x", reason="y", request_id=self.rid())
		self.assertEqual([frappe.db.get_value("Batch Issue", i, "status") for i in (issue, recalled)], ["Suspected", "Confirmed Recall"])

	def test_uc06_table6_e2_a_decision_needs_a_reason(self):
		issue = self.flag(self.batch(self.item()))
		for decision in ("Confirm Recall", "Clear"):
			with self.nothing_changes(), self.refused("Reason"):
				self.decide(issue, decision, reason="")

	def test_uc06_table6_e3_clearing_frees_only_eligible_stock(self):
		batch = self.batch(self.item(), qty=10)
		h = self.hold(batch, 3, kind="Damaged")
		issue = self.flag(batch)
		with self.refused("Evidence"):
			self.decide(issue, "Clear", evidence=None)
		self.decide(issue, "Clear")
		self.assertEqual((self.at(batch)["held"], self.at(batch)["available"], frappe.db.get_value("Stock Hold", h, "status")), (3, 7, "Active"))
		i = recall.trace(batch).issues[0]
		self.assertEqual((i.status, i.reason, i.evidence), ("Cleared", "Smells wrong", "Lab 7"))
		old = self.batch(self.item(), expiry_date=add_days(today(), -1))
		self.assertIn("still can't be dispatched", self.decide(self.flag(old), "Clear")["message"])

	def test_uc06_a7_table6_e4_a_reversal_is_its_own_record(self):
		batch = self.batch(self.item())
		issue = self.confirm(batch)
		with self.as_role(M) as boss:
			for field in ("review", "reason"):
				with self.refused("Missing"):
					recall.reverse_recall(**{**dict(issue=issue, review="Counted", reason="Wrong code"), field: ""}, request_id=self.rid())
			recall.reverse_recall(issue=issue, review="Counted", reason="Wrong code", request_id=self.rid())
		t = recall.trace(batch)
		self.assertEqual(([(i.name, i.decision) for i in t.issues], [(r.batch_issue, r.reversed_by) for r in t.reversals], t.batch.status), ([(issue, "Confirm Recall")], [(issue, boss)], "Available"))
		row = next(r for r in reports.recall_history({})[1] if r.name == issue)
		self.assertIn("Wrong code", row.reversal)

	def test_uc06_table6_e5_a_failed_decision_leaves_the_batch_on_hold(self):
		batch = self.batch(self.item())
		issue = self.flag(batch)
		for decision in ("Confirm Recall", "Clear"):
			for step in ("fdirt.recall.refresh_batch", "fdirt.recall.finish", "fdirt.audit.log"):
				with self.subTest(f"{decision} {step}"), self.fails(step):
					self.decide(issue, decision)
		self.assertEqual((self.at(batch)["status"], frappe.db.get_value("Batch Issue", issue, "status")), ("On Hold", "Suspected"))


class UC07_Trace(Flow):
	def test_uc07_main_everything_about_one_batch(self):
		item, sup = self.item(name="Juice"), self.supplier("Pressed")
		batch = self.batch(item, sup, f"JU-{self.n}", 50)
		self.transfer(batch, 10, target=NAM)
		self.transfer(batch, 5, target=LIN, got=False)
		self.hold(batch, warehouse=NAM)
		sent = self.order(item, 6)
		self.dispatch(sent, batch, 4)
		waiting = self.order(item, 3)
		with self.as_role(R) as who:
			self.assertEqual([r.name for r in recall.search_batches(f"Pressed {self.n}")], [batch])
			recall.add_note(batch=batch, note="Called the supplier")
			t = recall.trace(batch)
		self.assertEqual((t.batch.supplier_name, t.batch.item, t.batch.code, len(t.receipts)), (frappe.db.get_value("Supplier", sup, "supplier_name"), item, f"JU-{self.n}", 1))
		self.assertEqual({(x.location, x.on_hand, x.status) for x in t.locations}, {("Georgetown", 31, "Available"), ("New Amsterdam", 10, "On Hold"), ("Goods In Transit", 5, "In Transit")})
		self.assertEqual([m.kind for m in t.movements], ["Receipt", "Transfer Sent", "Transfer Received", "Transfer Sent", "Dispatch"])
		self.assertEqual([(x.order, x.qty, x.order_status) for x in t.supplied], [(sent.name, 4, "Partially Dispatched")])
		self.assertEqual({(x.order, x.qty) for x in t.outstanding}, {(sent.name, 2), (waiting.name, 3)})
		self.assertEqual([(n.note, n.noted_by) for n in t.notes], [("Called the supplier", who)])

	def test_uc07_a1_table5_e1_no_match(self):
		self.assertEqual(recall.search_batches(f"zz{self.n}"), [])
		with self.refused("No batch was found for BATCH-NONE"):
			recall.trace("BATCH-NONE")

	def test_uc07_table5_e2_never_dispatched_still_shows_stock(self):
		batch = self.batch(self.item(), qty=9)
		self.hold(batch, 2)
		t = recall.trace(batch)
		self.assertEqual((t.supplied, [(x.on_hand, x.held) for x in t.locations]), ([], [(9, 2)]))

	def test_uc07_a2_table5_e3_missing_links_are_named(self):
		old = legacy.load(self.item(), self.supplier(), "OLD", {GEO: 6}, self.customer(), GEO, 2, FAR)
		self.assertTrue(any(m.startswith("Movement history") for m in recall.trace(old.batch).missing))
		item = self.item()
		batch = self.batch(item)
		note = self.dispatch(self.order(item, 2), batch, 2)["name"]
		self.assertEqual(recall.trace(batch).missing, [])
		for field, words in (("against_sales_order", "Orders"),):
			frappe.db.set_value("Delivery Note Item", {"parent": note}, field, None)
			t = recall.trace(batch)
			self.assertTrue(any(m.startswith(words) for m in t.missing), t.missing)
			self.assertEqual(t.total_supplied, 2)  # the gap is not read as "nobody"
		frappe.db.set_value("Batch", batch, "supplier", None)
		self.assertTrue(any(m.startswith("Supplier") for m in recall.trace(batch).missing))

	def test_uc07_table5_e4_customer_details_are_concealed(self):
		item = self.item()
		batch = self.batch(item)
		self.dispatch(self.order(item, 2, customer=self.customer("Private Shop", fdirt_phone="600-7")), batch, 2)
		with self.as_role(W):
			t = recall.trace(batch)
		self.assertEqual((t.supplied[0].customer_name, t.supplied[0].customer, t.supplied[0].phone, t.movements[-1].destination), ("Hidden", "Hidden", "", "Customer"))


class UC08_RecallReport(Flow):
	def ready(self):
		item = self.item()
		batch = self.batch(item, qty=30)
		self.dispatch(self.order(item, 5, customer=self.customer("Served")), batch, 5)
		self.order(item, 4, customer=self.customer("Waiting"))
		self.confirm(batch)
		return batch

	def pdf(self, name):
		frappe.local.response.pop("filecontent", None)
		recall.export_report_pdf(name)
		return frappe.local.response.filecontent

	def test_uc08_main_review_note_confirm_and_export(self):
		from io import BytesIO

		from pypdf import PdfReader

		batch = self.ready()
		with self.as_role(R) as who:
			name = recall.generate_report(batch=batch)["name"]
			self.assertIn("Draft", recall.view_report(name))
			recall.add_note(report=name, note="Shop was phoned")
			self.assertIn("Shop was phoned", recall.view_report(name))
			recall.confirm_report(name)
			pdf = self.pdf(name)
			with self.refused("finished"):
				recall.add_note(report=name, note="Too late")
		doc = frappe.get_doc("Recall Report", name)
		self.assertEqual((doc.status, doc.generated_by, doc.confirmed_by, bool(doc.generated_on)), ("Confirmed", who, who, True))
		text = " ".join(" ".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages).split())
		for words in ("Shop was phoned", f"Served {self.n}", f"Waiting {self.n}", "Recalled"):
			self.assertIn(words, text)
		self.assertEqual([n.note for n in recall.trace(batch).notes], ["Shop was phoned"])

	def test_uc08_a1_a4_table7_e1_missing_data_marks_it_incomplete(self):
		old = legacy.load(self.item(), self.supplier(), "OLD", {GEO: 6}, self.customer(), GEO, 2, FAR)
		r = recall.generate_report(batch=old.batch)
		html = recall.view_report(r["name"])
		self.assertEqual(r["completeness"], "Incomplete")
		for m in recall.trace(old.batch).missing:
			self.assertIn(frappe.utils.escape_html(m), html)

	def test_uc08_table7_e2_a_report_that_no_longer_matches_can_not_be_confirmed(self):
		batch = self.ready()
		name = recall.generate_report(batch=batch)["name"]
		services.remove_stock(batch=batch, warehouse=GEO, qty=5, outcome="Dispose", reason="x", request_id=self.rid())
		with self.nothing_changes(), self.refused("Generate a new report"):
			recall.confirm_report(name)
		recall.confirm_report(recall.generate_report(batch=batch)["name"])

	def test_uc08_a2_a6_table7_e3_a_failed_report_is_not_claimed(self):
		batch = self.ready()
		for step in ("fdirt.recall.gather", "fdirt.audit.log"):
			with self.subTest(step), self.fails(step):
				recall.generate_report(batch=batch)

	def test_uc08_a3_a5_table7_e4_a_failed_export_can_be_tried_again(self):
		name = recall.generate_report(batch=self.ready())["name"]
		with patch("fdirt.recall.make_pdf", side_effect=OSError("disk full")), self.refused("could not be made"):
			self.pdf(name)
		self.assertFalse(frappe.local.response.get("filecontent"))
		self.assertIn("Recall report", recall.view_report(name))
		self.assertTrue(self.pdf(name).startswith(b"%PDF"))

	def test_uc08_a7_waiting_orders_are_listed_apart(self):
		supplied, waiting = recall.view_report(recall.generate_report(batch=self.ready())["name"]).split("Open orders reserved against this batch")
		self.assertEqual([f"Waiting {self.n}" in supplied, f"Waiting {self.n}" in waiting, f"Served {self.n}" in supplied], [False, True, True])

	def test_uc08_only_some_roles_make_and_see_reports(self):
		batch = self.ready()
		name = recall.generate_report(batch=batch)["name"]
		for role in access.ROLES:
			with self.subTest(role), self.as_role(role):
				for allowed, act in ((role in (R, M), lambda: recall.generate_report(batch=batch)), (role in (R, M, A, X), lambda: recall.view_report(name))):
					if allowed:
						act()
					else:
						with self.refused("not allowed"):
							act()


class UC09_AccessAndHistory(Flow):
	def test_uc09_main_work_is_recorded_and_reviewed(self):
		batch = self.batch(self.item())
		with self.as_role(W, GEO) as staff:
			sent = self.transfer(batch, 2, got=False)
		with self.as_role(M, GEO):
			row = next(r for r in reports.system_history({"warehouse": GEO})[1] if r.reference_name == sent and r.action == "Confirmed")
		self.assertEqual((row.user, row.action, bool(row.happened_on), batch in row.summary), (staff, "Confirmed", True, True))

	def test_uc09_a1_no_sign_in_no_access(self):
		frappe.set_user("Guest")
		for act in (api.dashboard, lambda: recall.trace("x"), lambda: self.flag("x"), lambda: frappe.get_list("Batch")):
			with self.refused(error=frappe.PermissionError):
				act()

	def test_uc09_a2_unauthorised_access_shows_a_message(self):
		with self.as_role(W), self.refused("You are not allowed to dispatch an order"):
			orders.dispatch_order(order="x", lines="[]", request_id=self.rid())

	def test_uc09_a3_customer_records_are_closed_to_warehouse_staff(self):
		customer = self.customer(fdirt_phone="600-3")
		with self.as_role(W):
			for act in (lambda: frappe.get_doc("Customer", customer).check_permission("read"), lambda: frappe.get_list("Customer"), lambda: reports.run("Dispatch History")):
				with self.refused(error=frappe.PermissionError):
					act()

	def test_uc09_a4_no_history_no_change(self):
		item, customer = self.item(), self.customer()
		batch = self.batch(item)
		for name, act in (
			("customer", lambda: frappe.get_doc("Customer", customer).update({"fdirt_phone": "1"}).save()), ("transfer", lambda: self.transfer(batch, 1, got=False)),
			("order", lambda: self.order(item, 1, customer=customer)), ("hold", lambda: self.hold(batch)), ("flag", lambda: self.flag(batch)), ("receipt", lambda: self.receive(item)),
		):
			with self.subTest(name), self.fails("fdirt.audit.log"):
				act()

	def test_uc09_a5_history_can_not_be_changed_or_deleted(self):
		self.item()
		for doctype in ("Audit Entry", "Denied Request"):
			if doctype == "Denied Request":
				frappe.get_doc({"doctype": doctype, "user": "x", "action": "x", "message": "x"}).insert()
			name = frappe.get_all(doctype, limit=1, pluck="name")[0]
			with self.subTest(doctype), self.nothing_changes():
				with self.refused():
					frappe.delete_doc(doctype, name, force=True)
				with self.refused():
					frappe.get_doc(doctype, name).update({"user": "someone else"}).save()
				with self.refused("can not be changed"):
					frappe.db.sql(f"delete from `tab{doctype}` where name = %s", name)

	def test_uc09_unreadable_history_is_an_error_not_an_empty_list(self):
		with self.as_role(M), patch("frappe.get_list", side_effect=OSError("disk error")), self.refused("disk error"):
			reports.system_history({})


class BusinessRules(Flow):
	def test_br01_a_batch_is_supplier_product_and_code_together(self):
		one, two, s1, s2 = self.item(), self.item(), self.supplier(), self.supplier()
		made = {self.batch(i, s, c) for i in (one, two) for s in (s1, s2) for c in ("A", "B")}
		self.assertEqual(len(made), 8)
		self.assertEqual(self.batch(one, s1, "A", 3), min(b for b in made if frappe.db.get_value("Batch", b, ["item", "supplier", "fdirt_supplier_batch_code"]) == (one, s1, "A")))

	def test_br02_many_receipts_one_batch_and_transfers_make_no_new_one(self):
		item, sup = self.item(), self.supplier()
		batch = self.batch(item, sup, "A", 10)
		self.receive(item, sup, "A", 5, NAM)
		self.transfer(batch, 4)
		self.assertEqual((frappe.db.count("Batch", {"item": item}), sum(stock.on_hand([batch]).values())), (1, 15))

	def test_pf11_no_order_is_confirmed_for_unavailable_stock(self):
		item = self.item()
		held, recalled, expired = self.batch(item), self.batch(item), self.batch(item, expiry_date=add_days(today(), -1))
		self.hold(held)
		self.confirm(recalled)
		with self.refused("not available", held, "On Hold", recalled, "Recalled", expired, "Expired"):
			self.order(item, 1)

	def test_pf14_the_dashboard_shows_what_needs_doing(self):
		item = self.item()
		batch = self.batch(item, qty=10, expiry_date=add_days(today(), 10))
		order = self.order(item, 12)
		d = api.dashboard()
		self.assertIn(batch, [x["batch"] for x in d["expiring"]])
		self.assertEqual([(x.short, x.reason) for x in d["needs"] if x.order == order.name], [(2, "Not enough stock")])
		self.assertGreaterEqual(d["open_orders"], 1)
		self.assertEqual({x["location"] for x in d["locations"]} & {"Georgetown"}, {"Georgetown"})


__all__ = ["TRANSIT"]
