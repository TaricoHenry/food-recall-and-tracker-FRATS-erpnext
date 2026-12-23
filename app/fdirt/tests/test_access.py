"""FR-088 to FR-096 and the security rules."""

import frappe

from fdirt import api, audit
from fdirt.tests.base import GEO, LIN, Case, access, recall, services, stock

W, O, R, M, X, A, E = access.WAREHOUSE, access.ORDERS, access.RECALL, access.MANAGER, access.EXECUTIVE, access.ADMIN, access.EDITOR


class Roles(Case):
	def test_fr090_what_each_role_may_do(self):
		allowed = {
			"receive": {W, M}, "transfer": {W, M}, "confirm_transfer": {W, M}, "request_adjustment": {W, M}, "hold_stock": {W, M},
			"dispatch": {O, M}, "order": {O, M}, "return": {O, W, M}, "flag": {W, O, R, M, A}, "trace": {W, O, R, M, A},
			"view_stock": {W, O, R, M, A, X}, "dashboard": {W, O, R, M, A, X}, "note": {R, M}, "report": {R, M}, "view_report": {R, M, A, X}, "archive": {R, M, A},
			**{a: {M} for a in ("approve_adjustment", "resolve_discrepancy", "release_hold", "remove_stock", "move_held", "decide_recall", "reverse_recall", "correct_dates")},
		}
		self.assertEqual(set(allowed), set(access.ACTIONS))
		for role in access.ROLES:
			user = self.user(role)
			self.assertEqual({a for a in allowed if access.can(a, GEO, user)}, {a for a in allowed if role in allowed[a]}, role)

	def test_fr088_a_role_counts_only_at_its_location(self):
		item = self.item()
		with self.as_role(W, LIN), self.refused("at Georgetown", "not assigned"):
			self.receive_as(item)
		with self.as_role(W, GEO):
			self.receive_as(item)

	def receive_as(self, item):
		me = frappe.session.user
		frappe.set_user("Administrator")
		sup = self.supplier()
		frappe.set_user(me)
		return self.receive(item, sup)

	def test_someone_without_a_role_can_do_nothing(self):
		email = f"none-{self.n}@example.com"
		frappe.flags.in_import = True
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "None", "send_welcome_email": 0}).insert(ignore_permissions=True)
		frappe.flags.in_import = False
		for user in (email, "Guest"):
			frappe.set_user(user)
			for call in (api.stock_board, api.dashboard, lambda: recall.search_batches("a"), lambda: api.product("x")):
				with self.refused("not allowed", error=frappe.PermissionError):
					call()

	def test_fr091_warehouse_staff_can_not_open_customers(self):
		customer = self.customer(fdirt_phone="600-1234")
		with self.as_role(W):
			for doctype in ("Customer", "Sales Order", "Delivery Note"):
				self.assertFalse(frappe.has_permission(doctype, "read"), doctype)
			with self.refused(error=frappe.PermissionError):
				frappe.get_list("Customer")
		with self.as_role(X):
			doc = frappe.get_doc("Customer", customer)
			doc.apply_fieldlevel_read_permissions()
			self.assertFalse(doc.get("fdirt_phone"))
		with self.as_role(O):
			doc = frappe.get_doc("Customer", customer)
			doc.apply_fieldlevel_read_permissions()
			self.assertEqual(doc.fdirt_phone, "600-1234")

	def test_no_gfd_role_can_write_stock_or_decisions_directly(self):
		sealed = ("Purchase Receipt", "Stock Entry", "Delivery Note", "Stock Ledger Entry", "Batch", "Batch Issue", "Stock Hold", "Stock Adjustment", "Transfer Discrepancy", "Recall Report", "Recall Reversal", "Investigation Note", "Audit Entry", "Denied Request", "Stock Reconciliation", "Serial and Batch Bundle", "Stock Reservation Entry")
		for role in (W, O, R, M, X, E):
			user = self.user(role)
			for doctype in sealed:
				for right in ("create", "write", "submit", "cancel", "delete"):
					self.assertFalse(frappe.has_permission(doctype, right, user=user), (role, doctype, right))

	def test_even_an_administrator_uses_the_buttons(self):
		batch = self.batch(self.item())
		issue = self.flag(batch)
		with self.as_role(A), self.refused():
			doc = frappe.get_doc("Batch Issue", issue)
			doc.status = "Cleared"
			doc.save()
		with self.as_role(A), self.refused():
			doc = frappe.get_doc("Batch", batch)
			doc.expiry_date = "2040-01-01"
			doc.save()

	def test_assignment_gives_and_takes_the_role(self):
		user = self.user(M, GEO)
		self.assertIn(M, frappe.get_roles(user))
		frappe.delete_doc("Location Assignment", frappe.db.get_value("Location Assignment", {"user": user}))
		frappe.clear_cache(user=user)
		self.assertNotIn(M, frappe.get_roles(user))
		self.assertFalse(access.can("decide_recall", GEO, user))


class History(Case):
	def entries(self, doctype, name):
		return frappe.get_all("Audit Entry", filters={"reference_doctype": doctype, "reference_name": name}, fields=["*"], order_by="creation")

	def test_fr094_who_when_and_what(self):
		supplier = self.supplier("Old name")
		with self.as_role(M) as boss:
			doc = frappe.get_doc("Supplier", supplier)
			doc.supplier_name = "New name"
			doc.save()
		entry = self.entries("Supplier", supplier)[-1]
		self.assertEqual((entry.user, entry.action, bool(entry.happened_on)), (boss, "Changed", True))
		change = next(c for c in frappe.parse_json(entry.changes) if c[2] == "New name")
		self.assertIn("Old name", change[1])

	def test_every_kind_of_change_is_logged(self):
		item = self.item()
		r = self.receive(item, qty=10)
		batch = r["batch"]
		sent = self.transfer(batch, 4, got=3)
		order = self.order(item, 2)
		note = self.dispatch(order, batch, 1)["name"]
		issue = self.confirm(batch)
		for doctype, name in (("Item", item), ("Batch", batch), ("Purchase Receipt", r["name"]), ("Stock Entry", sent), ("Transfer Discrepancy", frappe.db.get_value("Transfer Discrepancy", {"transfer": sent})), ("Sales Order", order.name), ("Delivery Note", note), ("Batch Issue", issue)):
			self.assertTrue(self.entries(doctype, name), doctype)

	def test_fr096_history_can_not_be_edited_or_deleted(self):
		name = self.entries("Item", self.item())[0].name
		doc = frappe.get_doc("Audit Entry", name)
		doc.summary = "Nothing happened"
		with self.refused():
			doc.save()
		with self.refused():
			frappe.delete_doc("Audit Entry", name, force=True)
		for sql in ("update `tabAudit Entry` set user = 'x' where name = %s", "delete from `tabAudit Entry` where name = %s"):
			with self.refused("History can not be changed"):
				frappe.db.sql(sql, name)

	def test_fr095_managers_see_their_own_location(self):
		item = self.item()
		here, there = self.receive(item)["name"], self.receive(item, warehouse=LIN)["name"]
		with self.as_role(M, GEO):
			seen = {r.reference_name for r in frappe.get_list("Audit Entry", filters={"reference_name": ("in", [here, there])}, fields=["reference_name"])}
			self.assertEqual(seen, {here})
			self.assertFalse(frappe.has_permission("Audit Entry", "read", doc=self.entries("Purchase Receipt", there)[0].name))
		with self.as_role(W):
			self.assertFalse(frappe.has_permission("Audit Entry", "read"))

	def test_fr093_refusals_are_remembered(self):
		with self.as_role(W):
			with self.refused("You are not allowed to decide a recall"):
				access.require("decide_recall")
		self.assertEqual(frappe.local.fdirt_denied["action"], "decide_recall")


class Settings(Case):
	def test_login_rules(self):
		s = frappe.get_single("System Settings")
		self.assertEqual((s.session_expiry, s.allow_consecutive_login_attempts, s.allow_login_after_fail), ("00:20", 4, 900))

	def test_every_action_refuses_guests_and_changes_need_post(self):
		from fdirt import orders

		for module in (services, orders, recall):
			for name, fn in vars(module).items():
				if callable(fn) and getattr(fn, '__hash__', None) and fn in frappe.whitelisted and fn.__module__ == module.__name__:
					self.assertNotIn(fn, frappe.guest_methods, name)
					reads = ("dispatch_options", "search_batches", "trace", "view_report", "export_report_pdf")
					self.assertEqual("GET" in frappe.allowed_http_methods_for_whitelisted_func[fn], name in reads, name)


__all__ = ["History", "Roles", "Settings", "audit", "stock"]
