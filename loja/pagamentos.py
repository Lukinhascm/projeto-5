"""Integração com o Stripe em modo de teste.

O pedido só passa para PAGO depois que o Stripe confirma o pagamento.
Sem STRIPE_SECRET_KEY, nenhuma compra é marcada como paga por este módulo.
"""

import os

from django.conf import settings


def stripe_configurado():
    return bool(os.environ.get('STRIPE_SECRET_KEY', '').strip())


def _cliente_stripe():
    import stripe

    stripe.api_key = os.environ['STRIPE_SECRET_KEY'].strip()
    return stripe


def criar_sessao_checkout(pedido, request):
    stripe = _cliente_stripe()
    itens = []
    for item in pedido.itens.select_related('produto'):
        centavos = int((item.preco_unitario * 100).to_integral_value())
        itens.append({
            'price_data': {
                'currency': 'brl',
                'unit_amount': centavos,
                'product_data': {'name': item.produto.nome},
            },
            'quantity': item.quantidade,
        })
    return stripe.checkout.Session.create(
        mode='payment',
        client_reference_id=str(pedido.pk),
        success_url=request.build_absolute_uri(
            f'/pagamento/sucesso/?pedido={pedido.pk}'
        ) + '&session_id={CHECKOUT_SESSION_ID}',
        cancel_url=request.build_absolute_uri(
            f'/pagamento/cancelado/?pedido={pedido.pk}'
        ),
        line_items=itens,
    )


def confirmar_sessao(session_id, pedido):
    """Consulta o Stripe e só então marca o pedido como pago."""
    if not stripe_configurado() or not session_id:
        return False
    stripe = _cliente_stripe()
    sessao = stripe.checkout.Session.retrieve(session_id)
    pago = getattr(sessao, 'payment_status', None) == 'paid'
    mesmo_pedido = str(getattr(sessao, 'client_reference_id', '')) == str(pedido.pk)
    if not (pago and mesmo_pedido):
        return False
    if pedido.status == 'ABERTO':
        pedido.status = 'PAGO'
        pedido.save(update_fields=['status'])
    return True


def chave_publicavel():
    return os.environ.get('STRIPE_PUBLISHABLE_KEY', '').strip() or settings.STRIPE_PUBLISHABLE_KEY
