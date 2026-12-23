// List labels that tell the truth about recalls. ERPNext would show "Active" or "To Bill".
(() => {
	const tone = { Available: "green", "On Hold": "orange", Recalled: "red", Expired: "red", "Past Best Before": "red" };
	const set = (doctype, add_fields, get_indicator) => (frappe.listview_settings[doctype] = { add_fields, get_indicator });
	set("Batch", ["fdirt_status"], (d) => [__(d.fdirt_status || "Available"), tone[d.fdirt_status] || "green", `fdirt_status,=,${d.fdirt_status}`]);
	set("Delivery Note", ["is_return"], (d) => (d.is_return ? [__("Return"), "orange", "is_return,=,1"] : [__("Dispatched"), "green", "is_return,=,0"]));
	set("Purchase Receipt", ["fdirt_difference"], (d) => (d.fdirt_difference ? [__("Received with a difference"), "orange", "fdirt_difference,!=,0"] : [__("Received"), "green", "fdirt_difference,=,0"]));
	set("Stock Entry", ["fdirt_kind"], (d) => [__(d.fdirt_kind || "Movement"), "blue", `fdirt_kind,=,${d.fdirt_kind}`]);
})();
