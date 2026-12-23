frappe.query_reports["Order Status"] = {
	filters: [
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: ["", "Draft", "Pending", "Partially Dispatched", "Fully Dispatched", "Cancelled"] },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "warehouse", label: __("Location"), fieldtype: "Select", options: [{ value: "", label: __("All locations") }, ...fdirt.places(true)] },
		{ fieldname: "from_date", label: __("From date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To date"), fieldtype: "Date" },
	],
};
