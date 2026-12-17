import ast
from pathlib import Path

from django.test import SimpleTestCase


class PaymentModuleBoundaryTests(SimpleTestCase):
    def test_payments_does_not_import_other_modules_orm_models(self):
        root = Path(__file__).resolve().parents[1]
        for path in root.glob('*.py'):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    module = node.module or ''
                    self.assertNotIn(module, {'orders.models', 'inventory.models', 'catalog.models', 'pos.models', 'audit.models'}, str(path))

    def test_simulator_has_no_provider_transport_dependency(self):
        from payments import simulator
        tree = ast.parse(Path(simulator.__file__).read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(item.name.split('.')[0] for item in node.names)
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                imported.add((node.module or '').split('.')[0])
        self.assertEqual(imported, {'django', 'orders'})
