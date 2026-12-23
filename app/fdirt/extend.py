"""Small changes to ERPNext classes, kept to what the requirements need."""

import frappe
from frappe.model.document import Document
from frappe.utils import cint

from fdirt import stock


class RecordsExpiredStock(Document):
	"""ERPNext refuses any movement of an expired batch. We have to record what really happened:
	expired goods arrive, are counted, come back and are thrown away. fdirt.stock keeps them from
	customers, and dispatches keep ERPNext's own check as well."""

	def validate_batch_is_usable(self, idx, batch_no, expiry_date, disabled):
		to_customer = self.doctype == "Delivery Note" and not cint(self.get("is_return"))
		super().validate_batch_is_usable(idx, batch_no, expiry_date if to_customer else None, disabled)


class WrittenByServices(Document):
	"""The batch lines behind a stock movement. ERPNext saves them as the current user, but staff
	hold no direct rights to them: fdirt.services has already checked the action."""

	def check_permission(self, permtype="read", permlevel=None):
		if not frappe.flags.fdirt_moving:
			super().check_permission(permtype, permlevel)

	def _check_transition_permission(self, permtype):
		if not frappe.flags.fdirt_moving:
			super()._check_transition_permission(permtype)


class TakesTurns(Document):
	"""Orders reserve stock when they are confirmed. This check is the first thing a save does,
	before the order gets its number or its row is locked, so the stock lock always comes first."""

	def check_if_latest(self):
		stock.lock()
		super().check_if_latest()
