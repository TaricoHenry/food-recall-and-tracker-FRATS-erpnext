"""Loads a batch carried over from paper: balances and past sales, but no movement records.

This is the starting data for Test Case 5, data set C (FR-086). It writes rows directly because
the app itself can't create stock without a movement. Used only by the demo and the tests.
"""

import frappe
from frappe.utils import add_days, get_datetime, today

from fdirt import stock
from fdirt.services import identity, moving


def load(item, supplier, code, balances, customer, supplied_from, supplied_qty, expiry_date=None):
	received = add_days(today(), -40)
	now = get_datetime(f"{received} 08:00:00")
	uom, company = frappe.db.get_value("Item", item, "stock_uom"), stock.company()
	batch = frappe.get_doc({
		"doctype": "Batch", "item": item, "supplier": supplier, "stock_uom": uom, "fdirt_supplier_batch_code": code,
		"fdirt_identity": identity(item, supplier, code), "expiry_date": expiry_date, "fdirt_first_received": received, "fdirt_status": stock.AVAILABLE, "batch_qty": sum(balances.values()),
	})
	batch.flags.ignore_permissions = True
	batch.insert()

	with moving():
		for warehouse, qty in balances.items():
			voucher = f"PAPER-{batch.name}-{frappe.scrub(warehouse)[:12]}"
			bundle = frappe.get_doc({
				"doctype": "Serial and Batch Bundle", "name": f"SBB-{voucher}", "docstatus": 1, "item_code": item, "has_batch_no": 1, "warehouse": warehouse,
				"type_of_transaction": "Inward", "total_qty": qty, "voucher_type": "Stock Reconciliation", "voucher_no": voucher, "company": company,
				"posting_datetime": now,
				"entries": [{"batch_no": batch.name, "qty": qty, "warehouse": warehouse, "idx": 1, "docstatus": 1, "item_code": item, "type_of_transaction": "Inward", "voucher_type": "Stock Reconciliation", "voucher_no": voucher, "voucher_detail_no": voucher, "posting_datetime": now, "is_cancelled": 0}],
			})
			_raw(bundle)
			_raw(frappe.get_doc({
				"doctype": "Stock Ledger Entry", "name": frappe.generate_hash(length=12), "docstatus": 1, "item_code": item, "warehouse": warehouse, "company": company,
				"posting_date": received, "posting_time": "08:00:00", "posting_datetime": now, "voucher_type": "Stock Reconciliation", "voucher_no": voucher,
				"actual_qty": qty, "qty_after_transaction": qty, "stock_uom": uom, "serial_and_batch_bundle": bundle.name, "has_batch_no": 1, "is_cancelled": 0,
			}))
			_bin(item, warehouse)

	customer_name, item_name = frappe.db.get_value("Customer", customer, "customer_name"), frappe.db.get_value("Item", item, "item_name")
	common = {"customer": customer, "customer_name": customer_name, "company": company, "currency": "GYD", "conversion_rate": 1, "docstatus": 1}
	line = {"item_code": item, "item_name": item_name, "qty": supplied_qty, "stock_qty": supplied_qty, "uom": uom, "stock_uom": uom, "conversion_factor": 1, "warehouse": supplied_from, "docstatus": 1, "idx": 1}
	order = frappe.get_doc({
		"doctype": "Sales Order", **common, "transaction_date": add_days(today(), -20), "delivery_date": add_days(today(), -18), "set_warehouse": supplied_from, "naming_series": "ORD-.####",
		"status": "Completed", "per_delivered": 100, "fdirt_status": "Fully Dispatched",
		"items": [{**line, "delivery_date": add_days(today(), -18), "delivered_qty": supplied_qty, "fdirt_dispatched": supplied_qty}],
	})
	order.set_new_name()
	_raw(order)
	note = frappe.get_doc({
		"doctype": "Delivery Note", **common, "posting_date": add_days(today(), -18), "posting_time": "10:00:00", "naming_series": "DSP-.####", "status": "Completed",
		"fdirt_order_status": "Fully Dispatched",
		"items": [{**line, "batch_no": batch.name, "against_sales_order": order.name, "so_detail": order.items[0].name}],
	})
	note.set_new_name()
	_raw(note)
	return frappe._dict(batch=batch.name, order=order.name, dispatch=note.name)


def _raw(doc):
	if not doc.name:
		doc.set_new_name()
	doc.set_user_and_timestamp()
	for child in doc.get_all_children():
		if not child.name:
			child.name = frappe.generate_hash(length=12)
		child.parent, child.parenttype = doc.name, doc.doctype
	doc.db_insert()
	for child in doc.get_all_children():
		child.db_insert()


def _bin(item, warehouse):
	from erpnext.stock.utils import get_or_make_bin

	qty = sum(stock.on_hand(items=[item], warehouses=[warehouse]).values())
	frappe.db.set_value("Bin", get_or_make_bin(item, warehouse), {"actual_qty": qty, "projected_qty": qty})
