"""Expand the closed operation set without rewriting immutable historical facts."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('payments', '0006_authorized_get_journal')]
    operations = [
        migrations.RemoveConstraint(model_name='paymentoperation', name='pay_operation_action'),
        migrations.AddConstraint(model_name='paymentoperation', constraint=models.CheckConstraint(
            condition=models.Q(action__in=('intent', 'attempt', 'refund', 'dispatch', 'recover',
                'notify', 'advance', 'reconcile', 'provider_prepare', 'guest_checkout')),
            name='pay_operation_action')),
    ]
