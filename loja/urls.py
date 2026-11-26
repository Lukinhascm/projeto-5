from django.urls import path

from . import api_views, views

urlpatterns = [
    path('', views.catalogo, name='catalogo'),
    path('carrinho/', views.ver_carrinho, name='carrinho'),
    path('carrinho/adicionar/<int:produto_id>/', views.adicionar_ao_carrinho, name='adicionar_carrinho'),
    path('carrinho/remover/<int:produto_id>/', views.remover_do_carrinho, name='remover_carrinho'),
    path('checkout/', views.finalizar_compra, name='checkout'),
    path('painel/', views.painel_vendedor, name='painel_vendedor'),
    path('meus-pedidos/', views.meus_pedidos, name='meus_pedidos'),
    path('avaliar/<int:produto_id>/', views.avaliar_produto, name='avaliar_produto'),
    path('pagamento/iniciar/<int:pedido_id>/', views.iniciar_pagamento, name='iniciar_pagamento'),
    path('pagamento/sucesso/', views.pagamento_sucesso, name='pagamento_sucesso'),
    path('pagamento/cancelado/', views.pagamento_cancelado, name='pagamento_cancelado'),
    path('pagamento/webhook/', views.stripe_webhook, name='stripe_webhook'),
    path('api/produtos/', api_views.ProdutoListCreateView.as_view(), name='api-produtos'),
    path('api/pedidos/', api_views.PedidoCreateView.as_view(), name='api-pedidos'),
    path('api/avaliacoes/', api_views.AvaliacaoListCreateView.as_view(), name='api-avaliacoes'),
]
