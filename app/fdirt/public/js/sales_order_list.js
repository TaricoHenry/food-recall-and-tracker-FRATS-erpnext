// Show our order status, not ERPNext's billing status.
frappe.listview_settings["Sales Order"] = {
	add_fields: ["fdirt_status", "fdirt_reallocate"],
	has_indicator_for_draft: 1,
	has_indicator_for_cancelled: 1,
	get_indicator(doc) {
		if (doc.fdirt_reallocate) return [__("Needs other stock"), "red", "fdirt_reallocate,=,1"];
		const tone = { Draft: "gray", Pending: "orange", "Partially Dispatched": "blue", "Fully Dispatched": "green", Cancelled: "gray" };
		return [__(doc.fdirt_status), tone[doc.fdirt_status] || "gray", `fdirt_status,=,${doc.fdirt_status}`];
	},
};
