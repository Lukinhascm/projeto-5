import os
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import pagamentos
from .models import Avaliacao, ItemPedido, Pedido, Produto


def catalogo(request):
    return render(request, 'loja/catalogo.html')


@require_POST
def adicionar_ao_carrinho(request, produto_id):
    carrinho = request.session.get('carrinho', {})
    chave = str(produto_id)  # chaves de sessão (JSON) precisam ser texto
    carrinho[chave] = carrinho.get(chave, 0) + 1
    request.session['carrinho'] = carrinho
    request.session.modified = True  # avisa o Django que o dict interno mudou
    if request.headers.get('x-requested-with') == 'fetch':
        return JsonResponse({'itens': sum(carrinho.values())})
    messages.success(request, 'Produto adicionado ao carrinho.')
    return redirect('carrinho')


@require_POST
def remover_do_carrinho(request, produto_id):
    carrinho = request.session.get('carrinho', {})
    carrinho.pop(str(produto_id), None)
    request.session['carrinho'] = carrinho
    request.session.modified = True
    messages.success(request, 'Produto removido do carrinho.')
    return redirect('carrinho')


def _montar_carrinho(request):
    carrinho = request.session.get('carrinho', {})
    produtos = Produto.objects.filter(pk__in=[int(k) for k in carrinho])
    itens, total = [], Decimal('0')
    for produto in produtos:
        qtd = carrinho[str(produto.pk)]
        subtotal = produto.preco * qtd
        total += subtotal
        itens.append({'produto': produto, 'quantidade': qtd, 'subtotal': subtotal})
    return itens, total


def ver_carrinho(request):
    itens, total = _montar_carrinho(request)
    quantidade_total = sum(item['quantidade'] for item in itens)
    return render(request, 'loja/carrinho.html', {
        'itens': itens,
        'total': total,
        'quantidade_total': quantidade_total,
    })


def _valor_item():
    return ExpressionWrapper(
        F('quantidade') * F('preco_unitario'),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )


@login_required
def painel_vendedor(request):
    if not request.user.is_staff and not request.user.is_superuser:
        messages.error(request, 'Apenas vendedores acessam o painel.')
        return redirect('catalogo')

    itens = ItemPedido.objects.exclude(pedido__status='CANCELADO')
    if not request.user.is_superuser:
        itens = itens.filter(produto__vendedor=request.user)

    por_produto = itens.values(
        'produto__nome', 'produto__categoria__nome',
    ).annotate(
        quantidade=Sum('quantidade'),
        total=Sum(_valor_item()),
    ).order_by('produto__nome')
    por_categoria = itens.values(
        'produto__categoria__nome',
    ).annotate(
        quantidade=Sum('quantidade'),
        total=Sum(_valor_item()),
    ).order_by('produto__categoria__nome')
    totais = itens.aggregate(
        quantidade=Sum('quantidade'),
        total=Sum(_valor_item()),
    )
    return render(request, 'loja/painel.html', {
        'por_produto': por_produto,
        'por_categoria': por_categoria,
        'totais': totais,
    })


@login_required
def meus_pedidos(request):
    pedidos = Pedido.objects.filter(comprador=request.user).prefetch_related('itens__produto')
    return render(request, 'loja/meus_pedidos.html', {
        'pedidos': pedidos,
        'stripe_configurado': pagamentos.stripe_configurado(),
    })


@login_required
def avaliar_produto(request, produto_id):
    produto = get_object_or_404(Produto, pk=produto_id)
    pode_avaliar = ItemPedido.objects.filter(
        produto=produto,
        pedido__comprador=request.user,
        pedido__status__in=Pedido.STATUS_CONCLUIDOS,
    ).exists()
    if request.method == 'POST':
        try:
            nota = int(request.POST.get('nota', ''))
        except (TypeError, ValueError):
            messages.error(request, 'Informe uma nota de 1 a 5.')
            return redirect('avaliar_produto', produto_id=produto.id)
        avaliacao = Avaliacao(
            produto=produto,
            usuario=request.user,
            nota=nota,
            comentario=request.POST.get('comentario', '').strip(),
        )
        try:
            avaliacao.save()
        except ValidationError as erro:
            messages.error(request, ' '.join(erro.messages))
            return redirect('avaliar_produto', produto_id=produto.id)
        messages.success(request, 'Avaliação registrada.')
        return redirect('catalogo')
    avaliacoes = produto.avaliacoes.select_related('usuario')
    return render(request, 'loja/avaliar.html', {
        'produto': produto,
        'pode_avaliar': pode_avaliar,
        'avaliacoes': avaliacoes,
    })


@login_required
@require_POST
def finalizar_compra(request):
    carrinho = request.session.get('carrinho', {})
    if not carrinho:
        messages.warning(request, 'Seu carrinho está vazio.')
        return redirect('carrinho')
    try:
        with transaction.atomic():
            produtos = Produto.objects.select_for_update().filter(
                pk__in=[int(k) for k in carrinho])
            por_id = {p.pk: p for p in produtos}
            # 1) Valida o estoque de TODOS os itens antes de gravar qualquer coisa.
            for chave, qtd in carrinho.items():
                produto = por_id.get(int(chave))
                if produto is None or produto.estoque < qtd:
                    nome = produto.nome if produto else f'#{chave}'
                    raise ValueError(f'Estoque insuficiente para "{nome}".')
            # 2) Cria pedido e itens, copia o preço atual e baixa o estoque.
            pedido = Pedido.objects.create(comprador=request.user)
            for chave, qtd in carrinho.items():
                produto = por_id[int(chave)]
                ItemPedido.objects.create(
                    pedido=pedido, produto=produto,
                    quantidade=qtd, preco_unitario=produto.preco)
                Produto.objects.filter(pk=produto.pk).update(estoque=F('estoque') - qtd)
    except ValueError as erro:
        messages.error(request, f'{erro} Nenhum item foi comprado.')
        return redirect('carrinho')
    request.session['carrinho'] = {}  # só limpa depois do sucesso
    request.session.modified = True
    if pagamentos.stripe_configurado():
        try:
            sessao = pagamentos.criar_sessao_checkout(pedido, request)
        except Exception:
            messages.warning(
                request,
                f'Pedido #{pedido.pk} foi criado e continua em aberto. '
                'O Stripe não iniciou a cobrança, então ele não foi marcado como pago.',
            )
            return redirect('meus_pedidos')
        return redirect(sessao.url)
    messages.success(request, f'Pedido #{pedido.pk} realizado com sucesso!')
    messages.info(
        request,
        'O pedido ficou com status Aberto. Para marcá-lo como pago, configure '
        'o Stripe em modo de teste e conclua o pagamento em Meus pedidos.',
    )
    return redirect('catalogo')


@login_required
@require_POST
def iniciar_pagamento(request, pedido_id):
    pedido = get_object_or_404(Pedido, pk=pedido_id, comprador=request.user)
    if pedido.status != 'ABERTO':
        messages.warning(request, 'Este pedido não está aguardando pagamento.')
        return redirect('meus_pedidos')
    if not pagamentos.stripe_configurado():
        messages.warning(
            request,
            'Pagamento sandbox não configurado. Defina STRIPE_SECRET_KEY no arquivo .env. '
            'O pedido permanece em aberto e não foi marcado como pago.',
        )
        return redirect('meus_pedidos')
    try:
        sessao = pagamentos.criar_sessao_checkout(pedido, request)
    except Exception:
        messages.error(request, 'Não foi possível iniciar o pagamento no Stripe.')
        return redirect('meus_pedidos')
    return redirect(sessao.url)


@login_required
def pagamento_sucesso(request):
    pedido = get_object_or_404(
        Pedido, pk=request.GET.get('pedido'), comprador=request.user)
    session_id = request.GET.get('session_id', '')
    if pagamentos.confirmar_sessao(session_id, pedido):
        messages.success(request, f'Pagamento confirmado. Pedido #{pedido.pk} está pago.')
    else:
        messages.error(
            request,
            'O Stripe não confirmou este pagamento. O pedido continua sem ser marcado como pago.',
        )
    return redirect('meus_pedidos')


@login_required
def pagamento_cancelado(request):
    messages.warning(request, 'Pagamento cancelado. O pedido continua em aberto.')
    return redirect('meus_pedidos')


@csrf_exempt
@require_POST
def stripe_webhook(request):
    segredo = os.environ.get('STRIPE_WEBHOOK_SECRET', '').strip()
    if not segredo or not pagamentos.stripe_configurado():
        return HttpResponse(status=400)
    stripe = pagamentos._cliente_stripe()
    assinatura = request.META.get('HTTP_STRIPE_SIGNATURE', '')
    try:
        evento = stripe.Webhook.construct_event(request.body, assinatura, segredo)
    except Exception:
        return HttpResponse(status=400)
    if evento['type'] == 'checkout.session.completed':
        sessao = evento['data']['object']
        if sessao.get('payment_status') == 'paid':
            pedido = Pedido.objects.filter(
                pk=sessao.get('client_reference_id'), status='ABERTO').first()
            if pedido is not None:
                pedido.status = 'PAGO'
                pedido.save(update_fields=['status'])
    return HttpResponse(status=200)
