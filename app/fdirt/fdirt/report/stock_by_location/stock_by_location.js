frappe.query_reports["Stock by Location"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Location"), fieldtype: "Select", options: [{ value: "", label: __("All locations") }, ...fdirt.places(true)] },
		{ fieldname: "item", label: __("Product"), fieldtype: "Link", options: "Item" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: ["", "Available", "On Hold", "Recalled", "Expired", "Past Best Before", "In Transit"] },
	],
};
