"""The safety and quality targets (NFR-S1 to S6, SEC3, SEC4, Q1), with the number of cases the SRS asks for.

Speed, sign-in, idle time and HTTPS need a real network: see scripts/loadtest.sh and scripts/webcheck.mjs.
"""

import random
import time

import frappe

from fdirt import access, api, audit, reports
from fdirt.tests.base import GEO, LIN, Case, orders, recall, services, stock

M = access.MANAGER


class Safety(Case):
	def bad_and_good(self, n=20):
		"""n recalled batches of n products, each with an order that had reserved it, and n good ones."""
		rows = []
		for _ in range(n):
			item = self.item()
			bad = self.batch(item, qty=10)
			order = self.order(item, 5)
			self.confirm(bad)
			rows.append((item, bad, order))
		return rows

	def test_nfr_s1_s2_s3_forty_allocations_and_forty_dispatches(self):
		rows, messages, refused = self.bad_and_good(), [], 0
		held = lambda: stock.on_hand([b for _i, b, _o in rows])
		before = held()

		def attempt(act, batch):
			nonlocal refused
			frappe.db.savepoint("try")
			try:
				act()
			except Exception as e:
				refused += 1
				messages.append((batch, frappe.utils.strip_html(str(e))))
			frappe.db.rollback(save_point="try")

		for item, bad, order in rows:
			# NFR-S1: 20 different bad batches. A new order for the product, and the reserved order trying again.
			attempt(lambda i=item: self.order(i, 1), bad)
			options = orders.dispatch_options(order.name)["lines"][0]["batches"]
			self.assertEqual([(b["available"], b["suggested"]) for b in options if b["batch"] == bad], [(0, 0)])
			orders.reallocate(order=order.name)
			self.assertEqual(self.booked(order), {})  # asking again does not bring the bad batch back
			attempt(lambda i=item: self.order(i, 5), bad)
			# NFR-S2: pressed twice, sent straight to the server.
			rid = self.rid()
			for _ in range(2):
				attempt(lambda o=order, b=bad, r=rid: self.dispatch(o, b, 1, request_id=r), bad)
		self.assertEqual((refused, len(messages)), (80, 80))
		for batch, text in messages:  # NFR-S3
			self.assertIn(batch, text)
			self.assertIn("Recalled", text)
		self.assertEqual(held(), before)

	def test_nfr_s1_twenty_good_batches_are_not_blocked(self):
		for _ in range(20):
			item = self.item()
			batch = self.batch(item, qty=10)
			order = self.order(item, 5)
			self.assertEqual(self.booked(order), {batch: 5})
			self.dispatch(order, batch, 5)
			self.assertEqual(self.have(batch), 5)

	def test_nfr_s4_fifteen_recalls_list_exactly_what_was_worked_out_beforehand(self):
		plan = random.Random(4)
		for _ in range(15):
			item = self.item()
			batch, sent, kept = self.batch(item, qty=100), set(), set()
			away = plan.randint(1, 20)
			self.transfer(batch, away)
			for _ in range(plan.randint(0, 4)):
				customer, qty = self.customer(), plan.randint(1, 9)
				order = self.order(item, qty, customer=customer)
				self.dispatch(order, batch, qty)
				sent.add((order.name, customer, qty))
			for _ in range(plan.randint(0, 3)):
				qty = plan.randint(1, 5)
				kept.add((self.order(item, qty).name, qty))
			places = {("Georgetown", 100 - away - sum(q for *_x, q in sent)), ("Linden", away)}
			other = self.batch(self.item())
			start = time.monotonic()
			self.confirm(batch)
			t = recall.trace(batch)
			took = time.monotonic() - start
			self.assertLess(took, 5)
			self.assertEqual({(x.location, x.on_hand) for x in t.locations}, places)
			self.assertEqual({x.status for x in t.locations}, {"Recalled"})
			self.assertEqual({(x.order, x.customer, x.qty) for x in t.supplied}, sent)
			self.assertEqual({(x.order, x.qty) for x in t.outstanding}, kept)
			self.assertTrue(all(x.reallocate for x in t.outstanding))
			self.assertTrue(all(x.dispatched_on for x in t.supplied) and t.issues[0].raised_on and t.issues[0].decided_on)
			self.assertEqual(self.at(other)["status"], "Available")

	def test_nfr_s5_every_role_that_may_delete_only_archives(self):
		batch = self.batch(self.item())
		may = access.ACTIONS["archive"][0]
		for role in access.ROLES:
			note = recall.add_note(batch=batch, note=f"Kept for {role}")["name"]
			report = recall.generate_report(batch=batch)["name"]
			snapshot = frappe.db.get_value("Recall Report", report, "snapshot")
			with self.subTest(role), self.as_role(role) as who:
				for doctype, name in (("Investigation Note", note), ("Recall Report", report)):
					with self.refused():
						frappe.delete_doc(doctype, name)
					if role not in may:
						with self.refused("not allowed"):
							recall.archive(doctype, name)
						continue
					recall.archive(doctype, name)
			if role not in may:
				continue
			self.assertNotIn(note, [n.name for n in recall.trace(batch).notes])
			for reader in (access.ADMIN, M):  # the SRS says administrator and auditor; managers review history (FR-095)
				with self.subTest(f"{role}, read by {reader}"), self.as_role(reader):
					doc = frappe.get_doc("Investigation Note", note)
					doc.check_permission("read")
					self.assertEqual((doc.note, doc.archived_by, bool(doc.archived_on)), (f"Kept for {role}", who, True))
					frappe.get_doc("Recall Report", report).check_permission("read")
					self.assertIn(batch, recall.view_report(report))
					self.assertIn(note, frappe.get_list("Investigation Note", filters={"archived": 1}, pluck="name"))
			self.assertEqual(frappe.db.get_value("Recall Report", report, "snapshot"), snapshot)

	def test_nfr_s6_five_other_roles_can_not_release_quarantine(self):
		batch = self.batch(self.item())
		h = services.hold_stock(batch=batch, warehouse=GEO, hold_type="Quarantined", reason="x", request_id=self.rid())["name"]
		args = dict(hold=h, outcome="Release", reason="x", evidence="y")
		others = [r for r in access.ROLES if r != M]
		self.assertGreaterEqual(len(others), 5)
		for role in others:
			with self.subTest(role), self.as_role(role), self.refused("not allowed to release"):
				services.close_hold(**args, request_id=self.rid())
		self.assertEqual(self.at(batch)["available"], 0)
		with self.as_role(M):
			services.close_hold(**args, request_id=self.rid())


class History(Case):
	def test_nfr_sec4_three_entries_can_not_be_edited_or_deleted(self):
		batch = self.batch(self.item())
		self.transfer(batch, 1)
		names = frappe.get_all("Audit Entry", limit=3, order_by="creation desc", pluck="name")
		copy = lambda: frappe.get_all("Audit Entry", filters={"name": ("in", names)}, fields=["*"], order_by="name")
		before, refusals = copy(), 0
		self.assertEqual(len(before), 3)
		for name in names:  # as Administrator
			for act in (
				lambda: frappe.get_doc("Audit Entry", name).update({"summary": "x"}).save(), lambda: frappe.delete_doc("Audit Entry", name, force=True, ignore_permissions=True),
				lambda: frappe.client.set_value("Audit Entry", name, "user", "x"), lambda: frappe.client.delete("Audit Entry", name),
				lambda: frappe.db.sql("update `tabAudit Entry` set user = 'x' where name = %s", name), lambda: frappe.db.sql("delete from `tabAudit Entry` where name = %s", name),
			):
				with self.refused():
					act()
				refusals += 1
		self.assertEqual((copy(), refusals), (before, 18))


class Accuracy(Case):
	def test_nfr_q1_two_warehouses_against_sums_kept_apart(self):
		"""200 random steps. The expected figures are plain additions in this test, not read from the system."""
		pick = random.Random(2101)
		item, sup = self.item(), self.supplier()
		batches = [self.batch(item, sup, f"Q{i}", 100) for i in range(4)]
		want = {(b, w): 100 * (w == GEO) for b in batches for w in (GEO, LIN)}
		done = {}
		for _ in range(200):
			b, w, q = pick.choice(batches), pick.choice((GEO, LIN)), pick.randint(1, 12)
			other = LIN if w == GEO else GEO
			kind = pick.choice(("receive", "transfer", "adjust", "dispatch"))
			if kind != "receive" and want[b, w] < q:
				kind = "receive"
			if kind == "receive":
				self.receive(item, sup, f"Q{batches.index(b)}", q, w)
				want[b, w] += q
			elif kind == "transfer":
				self.transfer(b, q, w, other)
				want[b, w] -= q
				want[b, other] += q
			elif kind == "adjust":
				change = pick.choice((q, -q))
				a = services.request_adjustment(batch=b, warehouse=w, qty_change=change, reason="Count", request_id=self.rid())["name"]
				services.decide_adjustment(adjustment=a, approve=1, request_id=self.rid())
				want[b, w] += change
			else:
				self.dispatch(self.order(item, q, w), b, q, w)
				want[b, w] -= q
			done[kind] = done.get(kind, 0) + 1
		self.assertEqual(len(done), 4)
		self.assertTrue(all(n >= 20 for n in done.values()), done)
		shown = {(r["batch"], r["warehouse"]): r["on_hand"] for r in api.stock_board(text=item)["rows"]}
		for key, qty in want.items():
			with self.subTest(key):
				self.assertEqual(shown.get(key, 0), qty)
				self.assertEqual(sum(m.change for m in stock.movements(key[0], warehouse=key[1])), qty)
		for w in (GEO, LIN):
			self.assertEqual(frappe.db.get_value("Bin", {"item_code": item, "warehouse": w}, "actual_qty"), sum(q for (b, x), q in want.items() if x == w))


__all__ = ["audit", "reports"]
