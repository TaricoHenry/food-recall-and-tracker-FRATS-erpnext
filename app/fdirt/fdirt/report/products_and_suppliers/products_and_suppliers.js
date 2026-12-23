frappe.query_reports["Products and Suppliers"] = {
	filters: [
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: ["", "Active", "Inactive"] },
	],
};
