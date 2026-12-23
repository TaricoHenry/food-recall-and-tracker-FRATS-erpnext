frappe.query_reports["Expiry and Corrections"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Location"), fieldtype: "Select", options: [{ value: "", label: __("All locations") }, ...fdirt.places(true)] },
		{ fieldname: "days", label: __("Days ahead"), fieldtype: "Int", default: 30 },
	],
};
