frappe.query_reports["Adjustment History"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Location"), fieldtype: "Select", options: [{ value: "", label: __("All locations") }, ...fdirt.places(true)] },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: ["", "Pending Approval", "Approved", "Rejected"] },
	],
};
