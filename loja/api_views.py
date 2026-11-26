from decimal import Decimal, InvalidOperation

from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly

from .models import Avaliacao, Pedido, Produto
from .serializers import AvaliacaoSerializer, PedidoSerializer, ProdutoSerializer


class ProdutoListCreateView(generics.ListCreateAPIView):
    """GET é público; POST exige autenticação e define o vendedor automaticamente."""

    queryset = Produto.objects.select_related('categoria', 'vendedor').order_by('nome')
    serializer_class = ProdutoSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get_queryset(self):
        qs = super().get_queryset()
        categoria = self.request.query_params.get('categoria')
        if categoria:
            if categoria.isdigit():
                qs = qs.filter(categoria_id=int(categoria))
            else:
                qs = qs.filter(categoria__nome__iexact=categoria)
        preco_min = self._decimal('preco_min')
        preco_max = self._decimal('preco_max')
        if preco_min is not None:
            qs = qs.filter(preco__gte=preco_min)
        if preco_max is not None:
            qs = qs.filter(preco__lte=preco_max)
        return qs

    def _decimal(self, nome):
        bruto = self.request.query_params.get(nome)
        if bruto in (None, ''):
            return None
        try:
            return Decimal(bruto)
        except InvalidOperation:
            raise ValidationError({nome: 'Informe um valor numérico.'})

    def perform_create(self, serializer):
        serializer.save(vendedor=self.request.user)


class PedidoCreateView(generics.CreateAPIView):
    queryset = Pedido.objects.all()
    serializer_class = PedidoSerializer
    permission_classes = [IsAuthenticated]


class AvaliacaoListCreateView(generics.ListCreateAPIView):
    """Leitura pública. Criar avaliação exige login e compra concluída."""

    serializer_class = AvaliacaoSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get_queryset(self):
        qs = Avaliacao.objects.select_related('usuario', 'produto').order_by('-criado_em')
        produto = self.request.query_params.get('produto')
        if produto:
            qs = qs.filter(produto_id=produto)
        return qs

    def perform_create(self, serializer):
        serializer.save(usuario=self.request.user)
