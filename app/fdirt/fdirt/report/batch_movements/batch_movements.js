frappe.query_reports["Batch Movements"] = {
	filters: [
		{ fieldname: "batch", label: __("Batch"), fieldtype: "Link", options: "Batch" },
		{ fieldname: "item", label: __("Product"), fieldtype: "Link", options: "Item" },
		{ fieldname: "warehouse", label: __("Location"), fieldtype: "Select", options: [{ value: "", label: __("All locations") }, ...fdirt.places(true)] },
		{ fieldname: "from_date", label: __("From date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To date"), fieldtype: "Date" },
	],
};
