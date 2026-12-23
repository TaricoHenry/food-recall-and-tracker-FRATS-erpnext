"""bench --site <test site> execute fdirt.tests.run.run  (scripts/test.sh does this for you)"""

import importlib
import pkgutil
import sys
import unittest

import frappe

import fdirt.tests


def run(only=None):
	if not frappe.conf.fdirt_test_site:
		raise SystemExit("Refusing to run: this is not the test site.")
	names = [m.name for m in pkgutil.iter_modules(fdirt.tests.__path__) if m.name.startswith("test_") and (not only or only in m.name)]
	suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module(f"fdirt.tests.{n}")) for n in names)
	frappe.flags.mute_emails = True
	result = unittest.TextTestRunner(stream=sys.stdout, verbosity=1).run(suite)
	if not result.wasSuccessful():
		raise SystemExit(1)
