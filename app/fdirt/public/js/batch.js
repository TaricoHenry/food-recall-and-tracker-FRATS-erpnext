frappe.ui.form.on("Batch", {
	refresh(frm) {
		setTimeout(() => {
			frm.clear_custom_buttons();
			if (!frm.is_new() && fdirt.can("trace")) frm.add_custom_button(__("Trace this batch"), () => frappe.set_route("trace-batch", frm.doc.name)).removeClass("btn-default").addClass("btn-primary");
		}, 0);
	},
});
