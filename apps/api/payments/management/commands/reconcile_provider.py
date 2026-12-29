from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from payments.provider_reconciliation import run_once
from payments.webhook_auth import WebhookContext
from payments.providers.mercadopago import MercadoPagoOrders
from orders.safety import require_orders_test_context


class Command(BaseCommand):
    help = "Bounded fake GET reconciliation inside the authorized isolated test runner only."

    def add_arguments(self, parser):
        parser.add_argument("--limit",type=int,default=1)

    def handle(self,*args,**options):
        context=getattr(settings,"PAYMENT_WEBHOOK_TEST_CONTEXT",None)
        port=getattr(settings,"PAYMENT_RECONCILIATION_TEST_PORT",None)
        if (not getattr(settings,"PAYMENT_WEBHOOK_TEST_ENABLED",False)
                or not 1<=options['limit']<=20 or type(context) is not WebhookContext
                or type(port) is not MercadoPagoOrders):
            raise CommandError("Explicit isolated fictional executor configuration required")
        require_orders_test_context()
        for _ in range(options['limit']):
            result=run_once(context=context,port=port)
            self.stdout.write(result)
            if result=="IDLE":break
