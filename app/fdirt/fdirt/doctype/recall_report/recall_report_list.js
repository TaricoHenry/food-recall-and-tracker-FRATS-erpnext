frappe.listview_settings["Recall Report"] = {
	add_fields: ["status", "completeness", "archived"],
	filters: [["archived", "=", 0]],
	get_indicator: (doc) => (doc.archived ? [__("Archived"), "gray", "archived,=,1"] : doc.status === "Confirmed" ? [__("Confirmed"), "green", "status,=,Confirmed"] : [__("Draft"), "orange", "status,=,Draft"]),
};
