from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Avg
from rest_framework import serializers

from .models import Avaliacao, ItemPedido, Pedido, Produto


class ProdutoSerializer(serializers.ModelSerializer):
    categoria_nome = serializers.CharField(source='categoria.nome', read_only=True)
    vendedor_nome = serializers.CharField(source='vendedor.username', read_only=True)
    media_avaliacoes = serializers.SerializerMethodField()

    class Meta:
        model = Produto
        fields = [
            'id', 'nome', 'descricao', 'preco', 'estoque', 'categoria',
            'categoria_nome', 'vendedor', 'vendedor_nome', 'media_avaliacoes',
        ]
        read_only_fields = ['vendedor']

    def get_media_avaliacoes(self, obj):
        media = obj.avaliacoes.aggregate(media=Avg('nota'))['media']
        if media is None:
            return None
        return round(float(media), 2)


class ItemPedidoSerializer(serializers.ModelSerializer):
    class Meta:
        model = ItemPedido
        fields = ['produto', 'quantidade', 'preco_unitario']
        # O preço NUNCA vem do cliente: é copiado do banco.
        read_only_fields = ['preco_unitario']


class PedidoSerializer(serializers.ModelSerializer):
    itens = ItemPedidoSerializer(many=True)

    class Meta:
        model = Pedido
        fields = ['id', 'status', 'criado_em', 'itens']
        read_only_fields = ['status', 'criado_em']

    def validate_itens(self, itens):
        if not itens:
            raise serializers.ValidationError('O pedido precisa ter ao menos um item.')
        for item in itens:
            if item['quantidade'] < 1:
                raise serializers.ValidationError('A quantidade mínima é 1.')
        return itens

    def create(self, validated_data):
        # O DRF não cria objetos aninhados sozinho: fazemos aqui, em uma transação.
        itens_data = validated_data.pop('itens')
        comprador = self.context['request'].user
        with transaction.atomic():
            pedido = Pedido.objects.create(comprador=comprador, **validated_data)
            for item in itens_data:
                produto = Produto.objects.select_for_update().get(pk=item['produto'].pk)
                if produto.estoque < item['quantidade']:
                    raise serializers.ValidationError(
                        {'itens': f'Estoque insuficiente para "{produto.nome}".'})
                ItemPedido.objects.create(
                    pedido=pedido, produto=produto,
                    quantidade=item['quantidade'], preco_unitario=produto.preco)
                produto.estoque -= item['quantidade']
                produto.save()
        return pedido


class AvaliacaoSerializer(serializers.ModelSerializer):
    usuario = serializers.StringRelatedField(read_only=True)

    class Meta:
        model = Avaliacao
        fields = ['id', 'produto', 'usuario', 'nota', 'comentario', 'criado_em']
        read_only_fields = ['usuario', 'criado_em']

    def validate_nota(self, nota):
        if not 1 <= nota <= 5:
            raise serializers.ValidationError('A nota deve estar entre 1 e 5.')
        return nota

    def validate(self, dados):
        usuario = self.context['request'].user
        produto = dados.get('produto')
        if produto is not None and not ItemPedido.objects.filter(
            produto=produto,
            pedido__comprador=usuario,
            pedido__status__in=Pedido.STATUS_CONCLUIDOS,
        ).exists():
            raise serializers.ValidationError(
                'Só é possível avaliar um produto comprado em um pedido concluído (pago ou enviado).'
            )
        if produto is not None and Avaliacao.objects.filter(produto=produto, usuario=usuario).exists():
            raise serializers.ValidationError('Você já avaliou este produto.')
        return dados

    def create(self, validated_data):
        try:
            return Avaliacao.objects.create(**validated_data)
        except DjangoValidationError as erro:
            detalhe = getattr(erro, 'message_dict', None) or erro.messages
            raise serializers.ValidationError(detalhe)
