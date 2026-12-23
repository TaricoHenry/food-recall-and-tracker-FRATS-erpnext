"""FR-042 to FR-064, NFR-S1, NFR-S2 and Test Case 4."""

import frappe
from frappe.utils import add_days, today

from fdirt.tests.base import FAR, GEO, LIN, NAM, Case, json, orders, services, stock, access


class TestCase4(Case):
	"""FR-048-TC01: confirming an order with too little eligible stock."""

	def check(self, order, batch_places, ordered, reserved, unallocated):
		line = self.line(order)
		self.assertEqual((line["ordered"], line["reserved"], line["unallocated"]), (ordered, reserved, unallocated))
		self.assertEqual(self.status(order), "Pending")
		for batch, place, on_hand, available in batch_places:
			self.assertEqual((self.at(batch, place)["on_hand"], self.at(batch, place)["available"]), (on_hand, available))

	def put_back(self, order, batch, place, available):
		order.reload()
		order.cancel()
		self.assertEqual(self.status(order), "Cancelled")
		self.assertEqual(self.at(batch, place)["available"], available)

	def test_a_not_enough_stock(self):
		item = self.item(name="Cooking Oil")
		batch = self.batch(item, qty=6)
		order = self.order(item, 10)
		self.check(order, [(batch, GEO, 6, 0)], 10, 6, 4)
		self.put_back(order, batch, GEO, 6)

	def test_b_enough_stock(self):
		item = self.item(uom="Bag", name="White Sugar")
		batch = self.batch(item, qty=40, warehouse=NAM)
		order = self.order(item, 25, NAM)
		self.check(order, [(batch, NAM, 40, 15)], 25, 25, 0)
		self.put_back(order, batch, NAM, 40)

	def test_c_some_stock_on_hold(self):
		item = self.item(name="Corned Beef")
		good, held = self.batch(item, qty=30, warehouse=LIN), self.batch(item, qty=40, warehouse=LIN)
		self.flag(held, LIN)
		order = self.order(item, 50, LIN)
		self.check(order, [(good, LIN, 30, 0), (held, LIN, 40, 0)], 50, 30, 20)
		self.assertEqual(self.booked(order), {good: 30})
		self.assertEqual(self.at(held, LIN)["status"], "On Hold")
		self.put_back(order, good, LIN, 30)

	def test_d_some_stock_reserved(self):
		item = self.item(name="Evaporated Milk")
		batch = self.batch(item, qty=20)
		first = self.order(item, 12)
		order = self.order(item, 15)
		self.check(order, [(batch, GEO, 20, 0)], 15, 8, 7)
		self.assertEqual(self.booked(first), {batch: 12})
		self.put_back(order, batch, GEO, 8)
		self.assertEqual(self.booked(first), {batch: 12})


class Orders(Case):
	def test_fr047_050_draft_reserves_nothing(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		order = self.order(item, 4, submit=False)
		self.assertEqual((self.status(order), self.at(batch)["available"]), ("Draft", 10))
		order.submit()
		self.assertEqual((self.status(order), self.at(batch)["on_hand"], self.at(batch)["available"]), ("Pending", 10, 6))

	def test_missing_parts_are_named(self):
		with self.refused("Customer"):
			frappe.get_doc({"doctype": "Sales Order", "delivery_date": today(), "set_warehouse": GEO, "items": [{"item_code": self.item(), "qty": 1}]}).insert()

	def test_no_stock_at_all_is_refused_with_the_line(self):
		item = self.item(name="Salt")
		with self.refused("Salt", "Georgetown", "not available"):
			self.order(item, 5)

	def test_fr044_046_056_status_follows_dispatches(self):
		item = self.item()
		batch = self.batch(item, qty=20)
		order = self.order(item, 10)
		self.dispatch(order, batch, 6)
		self.assertEqual((self.status(order), self.line(order)), ("Partially Dispatched", {"ordered": 10, "reserved": 4, "unallocated": 0, "dispatched": 6, "outstanding": 4}))
		self.assertEqual(self.have(batch), 14)
		with self.refused("only 4 outstanding", "5"):
			self.dispatch(order, batch, 5)
		self.dispatch(order, batch, 4)
		self.assertEqual((self.status(order), self.have(batch), self.at(batch)["reserved"]), ("Fully Dispatched", 10, 0))
		with self.refused("Fully Dispatched"):
			self.dispatch(order, batch, 1)

	def test_dispatch_against_cancelled_or_draft_is_refused(self):
		item = self.item()
		batch = self.batch(item)
		draft = self.order(item, 1, submit=False)
		with self.refused("Draft"):
			self.dispatch(draft, batch, 1)
		order = self.order(item, 1)
		order.cancel()
		with self.refused("Cancelled"):
			self.dispatch(order, batch, 1)

	def test_fr049_one_orders_stock_is_not_anothers(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		first, second = self.order(item, 8), self.order(item, 6)
		self.assertEqual((self.line(first)["reserved"], self.line(second)["reserved"]), (8, 2))
		with self.refused("only 2", "4 short"):
			self.dispatch(second, batch, 6)
		self.assertEqual(self.have(batch), 10)

	def test_fr051_052_reduce_and_cancel_free_the_stock(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		order = self.order(item, 8)
		orders.change_quantity(order=order.name, line=order.items[0].name, qty=3)
		self.assertEqual((self.at(batch)["available"], self.line(order)["reserved"]), (7, 3))
		orders.change_quantity(order=order.name, line=order.items[0].name, qty=5)
		self.assertEqual(self.line(order)["reserved"], 5)
		self.dispatch(order, batch, 2)
		with self.refused("2 has already been dispatched"):
			orders.change_quantity(order=order.name, line=order.items[0].name, qty=1)
		with self.refused("can't be cancelled"):
			frappe.get_doc("Sales Order", order.name).cancel()
		orders.change_quantity(order=order.name, line=order.items[0].name, qty=2)
		self.assertEqual((self.status(order), self.at(batch)["available"]), ("Fully Dispatched", 8))

	def test_fr053_dispatches_stay(self):
		item = self.item()
		batch = self.batch(item)
		order = self.order(item, 2)
		note = frappe.get_doc("Delivery Note", self.dispatch(order, batch, 2)["name"])
		with self.refused("can't be cancelled"):
			note.cancel()
		with self.refused():
			frappe.delete_doc("Delivery Note", note.name, force=True)

	def test_two_lines_of_one_product(self):
		item = self.item()
		a, b = self.batch(item, qty=5, expiry_date="2028-01-01"), self.batch(item, qty=5, expiry_date="2029-01-01")
		order = self.order([(item, 5), (item, 5)], None)
		self.assertEqual((self.line(order, 0)["reserved"], self.line(order, 1)["reserved"]), (5, 5))
		self.dispatch(order, a, 5, line=0)
		self.dispatch(order, b, 3, line=1)
		self.assertEqual((self.line(order, 1)["outstanding"], self.line(order, 1)["reserved"], self.at(b)["reserved"]), (2, 2, 2))

	def test_two_batches_on_one_line_and_all_or_nothing(self):
		item = self.item()
		a, b = self.batch(item, qty=5, expiry_date="2028-01-01"), self.batch(item, qty=5, expiry_date="2029-01-01")
		order = self.order(item, 8)
		line = order.items[0].name
		self.flag(b)
		pay = lambda qa, qb: json.dumps([{"line": line, "batch": a, "warehouse": GEO, "qty": qa}, {"line": line, "batch": b, "warehouse": GEO, "qty": qb}])
		with self.refused(b, "On Hold"):
			orders.dispatch_order(order=order.name, lines=pay(5, 3), request_id=self.rid())
		self.assertEqual((self.have(a), self.have(b), self.status(order)), (5, 5, "Pending"))
		frappe.db.set_value("Batch Issue", {"batch": b}, "status", "Cleared")
		orders.dispatch_order(order=order.name, lines=pay(5, 3), request_id=self.rid())
		self.assertEqual((self.have(a), self.have(b), self.status(order)), (0, 2, "Fully Dispatched"))
		self.assertEqual(sorted(m.qty for m in stock.movements(item=item) if m.kind == "Dispatch"), [3, 5])

	def test_fr040_dispatch_sent_twice(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		order, rid = self.order(item, 4), self.rid()
		self.dispatch(order, batch, 2, request_id=rid)
		self.assertTrue(self.dispatch(order, batch, 2, request_id=rid)["duplicate"])
		self.assertEqual(self.have(batch), 8)

	def test_bad_dispatch_requests(self):
		item, other = self.item(), self.item()
		batch, wrong = self.batch(item), self.batch(other)
		order = self.order(item, 4)
		for qty in (0, -1, "x", "nan"):
			with self.refused("Quantity"):
				self.dispatch(order, batch, qty)
		with self.refused("but the order line is"):
			self.dispatch(order, wrong, 1)
		with self.refused("In Transit"):
			self.transfer(batch, 2, got=False)
			self.dispatch(order, batch, 1, warehouse="Goods In Transit - GFD")


	def test_fr055_search_by_customer_number_status_and_date(self):
		item, customer = self.item(), self.customer()
		self.batch(item)
		order = self.order(item, 4, customer=customer)
		mine = {"customer": customer}
		meta = frappe.get_meta("Sales Order")
		with self.as_role(access.ORDERS):
			for field, value, other in (("name", order.name, "ORD-none"), ("fdirt_status", "Pending", "Cancelled"), ("transaction_date", order.transaction_date, "2001-01-01")):
				found = frappe.get_list("Sales Order", filters={**mine, field: value}, pluck="name")
				self.assertEqual(found, [order.name], field)
				self.assertEqual(frappe.get_list("Sales Order", filters={**mine, field: other}), [], field)
				if field != "name":  # the list always has a box for the number
					self.assertTrue(meta.get_field(field).in_standard_filter, field)
			self.assertEqual(frappe.get_list("Sales Order", filters=mine, pluck="name"), [order.name])

	def test_erpnext_shortcuts_are_closed(self):
		item = self.item()
		self.batch(item)
		order = self.order(item, 4)
		booking = frappe.db.get_value("Stock Reservation Entry", {"voucher_no": order.name})
		with self.refused("Stock can only be changed"):
			order.cancel_stock_reservation_entries()
		with self.refused("Stock can only be changed"):
			frappe.get_doc("Stock Reservation Entry", booking).cancel()
		hooks = frappe.get_hooks("override_whitelisted_methods")
		for method, ours in hooks.items():
			if ours[-1] == "fdirt.guards.use_our_buttons":
				self.assertTrue(callable(frappe.get_attr(method)), method)
				with self.refused("Use the buttons", error=frappe.PermissionError):
					frappe.get_attr(ours[-1])()


class BatchChoice(Case):
	def picks(self, order):
		line = orders.dispatch_options(order.name)["lines"][0]
		return [(b["batch"], b["suggested"]) for b in line["batches"] if b["suggested"]]

	def test_fr059_earliest_expiry_then_received(self):
		item = self.item()
		late = self.batch(item, qty=5, expiry_date="2029-06-01")
		newer = self.batch(item, qty=5, expiry_date="2028-06-01", received_date=today())
		older = self.batch(item, qty=5, expiry_date="2028-06-01", received_date=add_days(today(), -5))
		order = self.order(item, 12)
		self.assertEqual([b.batch for b in stock.eligible(item, GEO, exclude_order=order.name)], [older, newer, late])
		self.assertEqual(self.picks(order), [(older, 5), (newer, 5), (late, 2)])

	def test_fr060_undated_goes_first_in_first_out(self):
		item = self.item(expiry=False)
		new = self.batch(item, qty=5)
		old = self.batch(item, qty=5, received_date=add_days(today(), -9))
		self.assertEqual(self.picks(self.order(item, 6)), [(old, 5), (new, 1)])

	def test_fr057_another_batch_can_be_sent(self):
		item = self.item()
		self.batch(item, qty=5, expiry_date="2028-01-01")
		later = self.batch(item, qty=5, expiry_date="2029-01-01")
		order = self.order(item, 4)
		self.dispatch(order, later, 4)
		sent = frappe.db.get_value("Delivery Note Item", {"against_sales_order": order.name}, ["batch_no", "warehouse", "qty"])
		self.assertEqual((sent, self.status(order)), ((later, GEO, 4), "Fully Dispatched"))
		self.assertEqual(self.booked(order), {})

	def test_fr058_061_062_blocked_batches_name_the_cause(self):
		item = self.item()
		good = self.batch(item, qty=50)
		order = self.order(item, 20)
		yesterday = add_days(today(), -1)
		expired = self.batch(item, expiry_date=yesterday)
		old = self.batch(item, best_before=yesterday)
		held, recalled, undated = self.batch(item), self.batch(item), self.batch(item, expiry_date=None)
		self.flag(held)
		self.confirm(recalled)
		local = self.batch(item)
		services.hold_stock(batch=local, warehouse=GEO, hold_type="Quarantined", reason="r", request_id=self.rid())
		for batch, words in ((expired, ("Expired", "expiry date")), (old, ("Past Best Before", "best-before date")), (held, ("On Hold",)), (recalled, ("Recalled",)), (undated, ("On Hold", "expiry date is missing")), (local, ("On Hold", "Quarantined"))):
			with self.refused(batch, *words):
				self.dispatch(order, batch, 1)
		self.assertEqual([b.batch for b in stock.eligible(item, GEO)], [good])
		today_only = self.batch(item, expiry_date=today(), best_before=today())
		self.dispatch(order, today_only, 1)

	def test_fr063_reserved_batch_that_expires_goes_on_the_list(self):
		item = self.item()
		batch = self.batch(item, qty=5)
		order = self.order(item, 5)
		frappe.db.set_value("Batch", batch, "expiry_date", add_days(today(), -1))
		self.assertIn(order.name, [r.order for r in orders.orders_needing_stock()])
		orders.nightly()
		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "fdirt_reallocate"), 1)
		self.assertEqual(frappe.db.get_value("Batch", batch, "fdirt_status"), "Expired")
		fresh = self.batch(item, qty=5)
		orders.reallocate(order=order.name)
		self.assertEqual((self.booked(order), frappe.db.get_value("Sales Order", order.name, "fdirt_reallocate")), ({fresh: 5}, 0))

	def test_nfr_s1_s2_twenty_tries_each(self):
		item = self.item()
		self.batch(item, qty=100, expiry_date="2031-01-01")
		order = self.order(item, 50)
		held, recalled = self.batch(item), self.batch(item)
		self.flag(held)
		self.confirm(recalled)
		for batch, word in ((held, "On Hold"), (recalled, "Recalled")):
			for _i in range(20):
				with self.refused(word):
					self.dispatch(order, batch, 1)
			self.assertEqual(self.have(batch), 10)
		self.assertFalse(frappe.db.exists("Delivery Note Item", {"batch_no": ("in", [held, recalled])}))


class Returns(Case):
	def test_fr054_returned_stock_waits_for_a_manager(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		order = self.order(item, 6)
		note = self.dispatch(order, batch, 6)["name"]
		row = frappe.db.get_value("Delivery Note Item", {"parent": note})
		back = lambda qty: orders.record_return(delivery_note=note, lines=json.dumps([{"line": row, "qty": qty}]), reason="Too many", request_id=self.rid())
		back(2)
		self.assertEqual((self.at(batch)["on_hand"], self.at(batch)["held"], self.at(batch)["available"]), (6, 2, 4))
		self.assertEqual((self.status(order), self.line(order)["dispatched"]), ("Fully Dispatched", 6))
		with self.refused("Only 6"):
			back(5)
		hold = frappe.db.get_value("Stock Hold", {"batch": batch, "hold_type": "Returned"})
		with self.as_role("GFD Order Staff"), self.refused("not allowed"):
			services.close_hold(hold=hold, outcome="Release", reason="x", evidence="x", request_id=self.rid())
		with self.as_role("GFD Manager"):
			services.close_hold(hold=hold, outcome="Release", reason="Sealed", evidence="Checked", request_id=self.rid())
		self.assertEqual(self.at(batch)["available"], 6)

	def test_return_of_an_expired_or_recalled_batch_is_still_counted(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		note = self.dispatch(self.order(item, 6), batch, 6)["name"]
		self.confirm(batch)
		frappe.db.set_value("Batch", batch, "expiry_date", add_days(today(), -1))
		row = frappe.db.get_value("Delivery Note Item", {"parent": note})
		orders.record_return(delivery_note=note, lines=json.dumps([{"line": row, "qty": 6}]), reason="Recall", request_id=self.rid())
		self.assertEqual((self.at(batch)["on_hand"], self.at(batch)["available"], self.at(batch)["status"]), (10, 0, "Recalled"))


__all__ = ["FAR", "BatchChoice", "Orders", "Returns", "TestCase4"]
