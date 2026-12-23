frappe.query_reports["Recall History"] = {
	filters: [
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: ["", "Suspected", "Pending Attention", "Confirmed Recall", "Cleared", "Reversed"] },
		{ fieldname: "from_date", label: __("From date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To date"), fieldtype: "Date" },
	],
};
