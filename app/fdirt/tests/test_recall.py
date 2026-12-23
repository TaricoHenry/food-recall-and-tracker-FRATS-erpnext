"""FR-065 to FR-087, NFR-S3 to S5 and Test Cases 3 and 5."""

from unittest.mock import patch

import frappe

from fdirt.setup import legacy
from fdirt.tests.base import FAR, GEO, LIN, NAM, Case, orders, recall, services, stock


class TestCase3(Case):
	"""TC-FR065-001: ordinary staff flag a suspected batch."""

	def test_a_valid_flag(self):
		item = self.item(name="Cooking Oil")
		batch = self.batch(item, qty=20)
		self.transfer(batch, 5)
		order = self.order(item, 3)
		with self.as_role("GFD Warehouse Staff", GEO) as staff:
			r = recall.flag_batch(batch=batch, warehouse=GEO, reason="Damage in packaging during stock inspection", request_id=self.rid())
		self.assertIn("on hold at every location", r["message"])
		issue = frappe.get_doc("Batch Issue", r["name"])
		self.assertEqual((issue.batch, issue.warehouse, issue.reason, issue.status, issue.raised_by), (batch, GEO, "Damage in packaging during stock inspection", "Suspected", staff))
		self.assertEqual({(x.warehouse, x.qty, x.hold_status) for x in issue.locations}, {(GEO, 15, "Held"), (LIN, 5, "Held")})
		for place in (GEO, LIN):
			self.assertEqual((self.at(batch, place)["status"], self.at(batch, place)["available"]), ("On Hold", 0))
		with self.refused(batch, "On Hold", issue.name):
			self.dispatch(order, batch, 1)
		# Authorised staff clear it; the issue stays in the history.
		with self.as_role("GFD Manager"):
			recall.decide_issue(issue=issue.name, decision="Clear", reason="Outer box only", evidence="Photo 12", request_id=self.rid())
		self.dispatch(order, batch, 1)
		self.assertEqual(frappe.db.get_value("Batch Issue", issue.name, "status"), "Cleared")

	def test_b_missing_location(self):
		batch = self.batch(self.item(name="Rice"))
		with self.as_role("GFD Warehouse Staff"):
			for field, label in (("warehouse", "Location"), ("reason", "Reason"), ("batch", "Batch")):
				args = {"batch": batch, "warehouse": GEO, "reason": "Suspected contamination", field: " " if field == "reason" else None}
				with self.refused("Missing", label):
					recall.flag_batch(**args, request_id=self.rid())
		self.assertFalse(frappe.db.exists("Batch Issue", {"batch": batch}))
		self.assertEqual(self.at(batch)["status"], "Available")


class Recalls(Case):
	def test_fr065_every_staff_role_can_flag_but_not_executives(self):
		for role in ("GFD Warehouse Staff", "GFD Order Staff", "GFD Recall Officer", "GFD Manager", "GFD Administrator"):
			batch = self.batch(self.item())
			with self.as_role(role):
				self.flag(batch)
			self.assertEqual(self.at(batch)["status"], "On Hold")
		with self.as_role("GFD Executive"), self.refused("not allowed"):
			self.flag(self.batch_as_admin())

	def batch_as_admin(self):
		me = frappe.session.user
		frappe.set_user("Administrator")
		try:
			return self.batch(self.item())
		finally:
			frappe.set_user(me)

	def test_fr068_092_only_a_manager_decides(self):
		batch = self.batch(self.item())
		issue = self.flag(batch)
		for role in ("GFD Warehouse Staff", "GFD Order Staff", "GFD Recall Officer", "GFD Executive", "GFD Administrator"):
			for decision in ("Confirm Recall", "Clear"):
				with self.as_role(role), self.refused("not allowed"):
					recall.decide_issue(issue=issue, decision=decision, reason="x", evidence="y", request_id=self.rid())
		with self.as_role("GFD Manager", LIN) as boss:
			recall.decide_issue(issue=issue, decision="Confirm Recall", reason="Lab result", warehouse=LIN, request_id=self.rid())
		doc = frappe.get_doc("Batch Issue", issue)
		self.assertEqual((doc.status, doc.decided_by, doc.decision_location, bool(doc.decided_on)), ("Confirmed Recall", boss, LIN, True))
		self.assertEqual(self.at(batch)["status"], "Recalled")

	def test_second_flag_points_to_the_first(self):
		batch = self.batch(self.item())
		issue = self.flag(batch)
		with self.refused(issue):
			self.flag(batch)

	def test_fr070_a_failed_hold_is_pending_attention_and_still_blocked(self):
		item = self.item()
		batch = self.batch(item, qty=10)
		self.transfer(batch, 4)
		order = self.order(item, 2)
		real = recall.hold_location

		def broken(issue, warehouse, qty):
			if warehouse == LIN:
				raise RuntimeError("Linden did not answer")
			real(issue, warehouse, qty)

		with patch("fdirt.recall.hold_location", broken):
			r = recall.flag_batch(batch=batch, warehouse=GEO, reason="x", request_id=self.rid())
			self.assertEqual(r["hold_status"], "Pending Attention")
			d = recall.decide_issue(issue=r["name"], decision="Confirm Recall", reason="x", request_id=self.rid())
		self.assertIn("NOT complete", d["message"])
		self.assertEqual(frappe.db.get_value("Batch Issue", r["name"], "status"), "Pending Attention")
		with self.refused(batch):
			self.dispatch(order, batch, 1)
		recall.decide_issue(issue=r["name"], decision="Confirm Recall", reason="Retried", request_id=self.rid())
		self.assertEqual(frappe.db.get_value("Batch Issue", r["name"], ["status", "hold_status"]), ("Confirmed Recall", "Held Everywhere"))

	def test_fr071_reversal_is_a_separate_record(self):
		item = self.item()
		batch = self.batch(item)
		issue = self.confirm(batch)
		before = frappe.db.get_value("Batch Issue", issue, ["reason", "decision_reason", "decided_by", "decision"])
		args = dict(issue=issue, review="Counted 10 sealed cases", reason="Wrong batch", request_id=self.rid())
		with self.as_role("GFD Recall Officer"), self.refused("not allowed"):
			recall.reverse_recall(**args)
		with self.refused("Review"):
			recall.reverse_recall(**{**args, "review": ""})
		with self.as_role("GFD Manager"):
			reversal = recall.reverse_recall(**args)["name"]
		self.assertEqual(frappe.db.get_value("Batch Issue", issue, ["reason", "decision_reason", "decided_by", "decision"]), before)
		self.assertEqual(frappe.db.get_value("Recall Reversal", reversal, "batch_issue"), issue)
		self.assertEqual(self.at(batch)["status"], "Available")

	def test_flagging_puts_reserved_orders_on_the_list(self):
		item = self.item()
		batch = self.batch(item, qty=5)
		order = self.order(item, 5)
		self.flag(batch)
		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "fdirt_reallocate"), 1)
		row = next(r for r in orders.orders_needing_stock() if r.order == order.name)
		self.assertIn("On Hold", row.reason)

	def test_managers_are_told(self):
		boss = self.user("GFD Manager")
		batch = self.batch(self.item())
		issue = self.flag(batch)
		self.assertTrue(frappe.db.exists("Notification Log", {"for_user": boss, "document_name": issue}))


class Tracing(Case):
	def test_fr072_search_every_way(self):
		item, sup = self.item(name="Tuna"), self.supplier("Harbour")
		batch = self.batch(item, sup, f"HB_%{self.n}")
		for text in (batch, f"HB_%{self.n}", item, f"Tuna {self.n}", f"Harbour {self.n}"):
			self.assertIn(batch, [r["name"] for r in recall.search_batches(text)], text)
		self.assertEqual(recall.search_batches(f"HBx%{self.n}"), [])

	def test_fr073_to_078_trace(self):
		item = self.item()
		batch = self.batch(item, qty=60)
		self.transfer(batch, 10)
		customers = [self.customer(fdirt_contact_name="Ann", fdirt_phone="600-0001") for _i in range(3)]
		for c, q in zip(customers, (5, 6, 7), strict=True):
			self.dispatch(self.order(item, q, customer=c), batch, q)
		waiting = self.order(item, 9)
		self.flag(batch)
		with self.as_role("GFD Recall Officer"):
			recall.add_note(batch=batch, note="Asked the supplier")
			t = recall.trace(batch)
		self.assertEqual([(x.customer, x.qty) for x in t.supplied], list(zip(customers, (5, 6, 7), strict=True)))
		self.assertEqual((t.customers, t.total_supplied, t.total_on_hand), (3, 18, 42))
		self.assertEqual([(x.order, x.qty, x.reallocate) for x in t.outstanding], [(waiting.name, 9, True)])
		self.assertEqual({(x.warehouse, x.on_hand, x.status) for x in t.locations}, {(GEO, 32, "On Hold"), (LIN, 10, "On Hold")})
		self.assertEqual([m.kind for m in t.movements], ["Receipt", "Transfer Sent", "Transfer Received", "Dispatch", "Dispatch", "Dispatch"])
		self.assertEqual((t.notes[0].note, t.supplied[0].phone, t.missing), ("Asked the supplier", "Ann · 600-0001", []))
		with self.as_role("GFD Warehouse Staff"):
			self.assertEqual(recall.trace(batch).supplied[0].phone, "")  # FR-091

	def test_nfr_s5_archived_notes_are_kept(self):
		batch = self.batch(self.item())
		note = recall.add_note(batch=batch, note="Secret")["name"]
		recall.archive("Investigation Note", note)
		self.assertEqual(recall.trace(batch).notes, [])
		self.assertEqual(frappe.db.get_value("Investigation Note", note, "note"), "Secret")
		with self.refused():
			frappe.delete_doc("Investigation Note", note, force=True)


class TestCase5(Case):
	"""FR079-TC01: the recall report and its PDF."""

	def supply(self, item, batch, rows):
		for name, qty in rows:
			self.dispatch(self.order(item, qty, customer=self.customer(name)), batch, qty)

	def report(self, batch):
		with self.as_role("GFD Recall Officer"):
			r = recall.generate_report(batch=batch)
			return r, recall.view_report(r["name"])

	def test_a_complete_batch_and_pdf(self):
		item, sup = self.item(uom="Unit", name="Frozen Chicken"), self.supplier("Fresh Farms Ltd.")
		batch = self.batch(item, sup, "FF-001", 200)
		self.transfer(batch, 50)
		services.hold_stock(batch=batch, warehouse=LIN, hold_type="Under Investigation", reason="Cold chain", request_id=self.rid())
		self.supply(item, batch, (("ABC Supermarket", 30), ("XYZ Store", 20)))
		facts = lambda: (stock.on_hand([batch]), len(stock.movements(batch)), frappe.db.count("Sales Order"), frappe.db.count("Delivery Note"))
		before = facts()
		r, html = self.report(batch)
		self.assertEqual(r["completeness"], "Complete")
		self.assertNotIn("incomplete", html)
		for words in ("Fresh Farms Ltd.", "Frozen Chicken", batch, "FF-001", "Georgetown", "Linden", "On Hold", "Available", "Transfer Sent", "ABC Supermarket", "XYZ Store"):
			self.assertIn(words, html)
		d = frappe._dict(frappe.parse_json(frappe.db.get_value("Recall Report", r["name"], "snapshot")))
		self.assertEqual({(x["location"], x["on_hand"], x["status"]) for x in d.locations}, {("Georgetown", 100, "Available"), ("Linden", 50, "On Hold")})
		self.assertEqual([x["qty"] for x in d.supplied], [30, 20])
		with self.as_role("GFD Recall Officer"):
			recall.confirm_report(r["name"])
			recall.export_report_pdf(r["name"])
		pdf = frappe.local.response.filecontent
		self.assertTrue(pdf.startswith(b"%PDF"))
		text = self.pdf_text(pdf)
		for words in ("Fresh Farms Ltd.", "Frozen Chicken", batch, "ABC Supermarket", "XYZ Store", "Transfer Sent", "Confirmed"):
			self.assertIn(words, text)
		self.assertEqual(facts(), before)

	def pdf_text(self, pdf):
		import io

		from pypdf import PdfReader

		return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())

	def test_b_another_complete_batch(self):
		item, sup = self.item(uom="Unit", name="Canned Beans"), self.supplier("Farm Fresh Supplies")
		batch = self.batch(item, sup, "CB-002", 160)
		self.transfer(batch, 40, GEO, NAM)
		self.supply(item, batch, (("Market Plus", 25), ("Daily Needs Store", 15)))
		self.flag(batch)
		r, html = self.report(batch)
		self.assertEqual(r["completeness"], "Complete")
		for words in ("Farm Fresh Supplies", "Canned Beans", "New Amsterdam", "Market Plus", "Daily Needs Store"):
			self.assertIn(words, html)
		self.assertEqual({(self.at(batch, w)["on_hand"], self.at(batch, w)["status"]) for w in (GEO, NAM)}, {(80, "On Hold"), (40, "On Hold")})

	def test_c_missing_movement_history(self):
		item, sup, cust = self.item(uom="Unit", name="Rice"), self.supplier("Green Valley Suppliers"), self.customer("City Grocery")
		old = legacy.load(item, sup, "RI-003", {GEO: 60, LIN: 30}, cust, GEO, 15, FAR)
		self.assertEqual(((self.at(old.batch)["on_hand"], self.at(old.batch)["status"]), (self.at(old.batch, LIN)["on_hand"], self.at(old.batch, LIN)["status"])), ((60, "Available"), (30, "Available")))
		r, html = self.report(old.batch)
		self.assertEqual((r["completeness"], stock.movements(old.batch)), ("Incomplete", []))
		for words in ("Green Valley Suppliers", "Rice", "City Grocery", old.order, "This report is incomplete", "Movement history", "Missing. No movement records exist"):
			self.assertIn(words, html)
		# The carried-over stock is real stock: it can be sold and traced from here on.
		self.dispatch(self.order(item, 5), old.batch, 5)
		self.assertEqual(self.have(old.batch), 55)

	def test_failed_export_says_so_and_saves_nothing(self):
		batch = self.batch(self.item())
		name = recall.generate_report(batch=batch)["name"]
		for broken in (OSError("disk full"), None):
			frappe.local.response.pop("filecontent", None)
			with patch("fdirt.recall.make_pdf", side_effect=broken, return_value=b"%PDF-1.4 cut off"), self.refused("could not be made"):
				recall.export_report_pdf(name)
			self.assertFalse(frappe.local.response.get("filecontent"))

	def test_fr081_a_stale_draft_can_not_be_confirmed(self):
		batch = self.batch(self.item())
		name = recall.generate_report(batch=batch)["name"]
		self.transfer(batch, 2)
		with self.refused("changed after this draft", "movements"):
			recall.confirm_report(name)

	def test_names_can_not_carry_code_into_the_report(self):
		with self.refused("HTML"):
			self.batch(self.item(), code="<script>alert(1)</script>")
		batch = self.batch(self.item(), code="A<1 & B")
		name = recall.generate_report(batch=batch)["name"]
		data = frappe.parse_json(frappe.db.get_value("Recall Report", name, "snapshot"))
		data["batch"]["supplier_name"] = "<script>alert(1)</script>"
		frappe.db.set_value("Recall Report", name, "snapshot", frappe.as_json(data))
		html = recall.view_report(name)
		self.assertIn("&lt;script&gt;alert(1)", html)
		self.assertIn("A&lt;1 &amp; B", html)
		self.assertNotIn("<script>alert", html)
