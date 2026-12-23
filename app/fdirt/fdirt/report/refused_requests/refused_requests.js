frappe.query_reports["Refused Requests"] = {
	filters: [
		{ fieldname: "user", label: __("User"), fieldtype: "Data" },
		{ fieldname: "from_date", label: __("From date"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -30) },
		{ fieldname: "to_date", label: __("To date"), fieldtype: "Date" },
	],
};
