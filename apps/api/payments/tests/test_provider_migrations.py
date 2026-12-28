from importlib import import_module
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class ProviderMigrationTests(TransactionTestCase):
    def test_additive_upgrade_preserves_historical_intent_and_does_not_bind_it(self):
        targets=[('payments','0003_immutable_evidence'),('orders','0007_web_payment_creation_guard'),
                 ('inventory','0005_returnedstockallocation_and_more'),('audit','0019_payment_audit_immutable')]
        executor=MigrationExecutor(connection);latest=executor.loader.graph.leaf_nodes()
        try:
            executor.migrate(targets)
            state=executor.loader.project_state(targets).apps
            from uuid import uuid4
            old=state.get_model('payments','PaymentIntent').objects.create(order_id=uuid4(),actor_id='fictional-legacy',snapshot_sha256='a'*64,amount_ars='2.50')
            command=state.get_model('payments','PaymentCommand').objects.create(intent=old,
                kind='CHARGE',amount_ars='2.50',scenario='APPROVE')
            request={'intent_id':str(old.pk),'scenario':'APPROVE'}
            result={'command_id':str(command.pk)}
            operation=state.get_model('payments','PaymentOperation').objects.create(
                operation_id=uuid4(),actor_id=old.actor_id,action='attempt',request_sha256='b'*64,
                request=request,result=result)
            executor=MigrationExecutor(connection);executor.migrate(latest)
            state=executor.loader.project_state(latest).apps
            row=state.get_model('payments','PaymentIntent').objects.get(pk=old.pk)
            self.assertEqual((row.actor_id,str(row.amount_ars),row.snapshot_sha256),('fictional-legacy','2.50','a'*64))
            migrated=state.get_model('payments','PaymentCommand').objects.get(pk=command.pk)
            self.assertEqual((migrated.intent_id,migrated.provider,migrated.scenario,
                migrated.state,str(migrated.amount_ars)),(old.pk,'SIMULATOR','APPROVE','QUEUED','2.50'))
            receipt=state.get_model('payments','PaymentOperation').objects.get(pk=operation.pk)
            self.assertEqual((receipt.actor_id,receipt.action,receipt.request_sha256,
                receipt.request,receipt.result),('fictional-legacy','attempt','b'*64,request,result))
            self.assertFalse(state.get_model('payments','ProviderBinding').objects.exists())
            self.assertFalse(state.get_model('orders','ExternalPaymentTerms').objects.exists())
        finally:MigrationExecutor(connection).migrate(latest)

    def test_historical_migrations_are_not_rewritten_or_used_for_data_conversion(self):
        from django.db import migrations
        for app,name in [('payments','0004_provider_foundation'),('orders','0008_external_payment_terms'),
                         ('inventory','0006_paid_reservation_commitment'),('audit','0020_provider_and_paid_events')]:
            module=import_module(app+'.migrations.'+name)
            self.assertFalse(any(isinstance(op,migrations.RunPython) for op in module.Migration.operations))
