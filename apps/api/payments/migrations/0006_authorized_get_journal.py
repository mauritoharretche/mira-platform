from django.db import migrations,models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies=[('payments','0005_durable_provider_reconciliation')]
    operations=[
        migrations.AlterField(model_name='providerfetch',name='job',field=models.ForeignKey(null=True,on_delete=django.db.models.deletion.PROTECT,to='payments.providerjob')),
        migrations.AddConstraint(model_name='providerfetch',constraint=models.CheckConstraint(
            condition=(models.Q(job__isnull=True,fence=0)|models.Q(job__isnull=False,fence__gte=1)),name='pay_fetch_authority_shape')),
    ]
