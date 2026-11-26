from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Categoria(models.Model):
    nome = models.CharField(max_length=80, unique=True)

    class Meta:
        verbose_name = 'categoria'
        verbose_name_plural = 'categorias'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Produto(models.Model):
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='produtos')
    categoria = models.ForeignKey(
        Categoria, on_delete=models.PROTECT, related_name='produtos')
    nome = models.CharField(max_length=150)
    descricao = models.TextField(blank=True)
    preco = models.DecimalField(max_digits=10, decimal_places=2)
    estoque = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = 'produto'
        verbose_name_plural = 'produtos'
        ordering = ['nome']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(estoque__gte=0),
                name='estoque_nao_negativo',
            ),
            models.CheckConstraint(
                condition=models.Q(preco__gte=0),
                name='preco_nao_negativo',
            ),
        ]

    def __str__(self):
        return self.nome


class Pedido(models.Model):
    STATUS_CHOICES = [
        ('ABERTO', 'Aberto'),
        ('PAGO', 'Pago'),
        ('ENVIADO', 'Enviado'),
        ('CANCELADO', 'Cancelado'),
    ]
    STATUS_CONCLUIDOS = ('PAGO', 'ENVIADO')

    comprador = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='pedidos')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ABERTO')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'pedido'
        verbose_name_plural = 'pedidos'
        ordering = ['-criado_em']

    @property
    def total(self):
        return sum(item.subtotal for item in self.itens.all())

    def __str__(self):
        return f'Pedido #{self.pk} de {self.comprador}'


class ItemPedido(models.Model):
    """Tabela intermediária explícita entre Pedido e Produto."""

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name='itens')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT)
    quantidade = models.PositiveIntegerField()
    # Preço no momento da compra (histórico): não muda se o produto mudar de preço.
    preco_unitario = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        verbose_name = 'item de pedido'
        verbose_name_plural = 'itens de pedido'

    @property
    def subtotal(self):
        return self.quantidade * self.preco_unitario

    def __str__(self):
        return f'{self.quantidade}x {self.produto}'


class Avaliacao(models.Model):
    """Avaliação de quem comprou o produto em um pedido concluído."""

    produto = models.ForeignKey(
        Produto, on_delete=models.CASCADE, related_name='avaliacoes')
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='avaliacoes')
    nota = models.PositiveSmallIntegerField()
    comentario = models.TextField(blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'avaliação'
        verbose_name_plural = 'avaliações'
        ordering = ['-criado_em']
        constraints = [
            models.UniqueConstraint(
                fields=['produto', 'usuario'],
                name='avaliacao_unica_por_usuario',
            ),
            models.CheckConstraint(
                condition=models.Q(nota__gte=1, nota__lte=5),
                name='nota_entre_1_e_5',
            ),
        ]

    def clean(self):
        erros = {}
        if self.nota is not None and not 1 <= self.nota <= 5:
            erros['nota'] = 'A nota deve estar entre 1 e 5.'
        if self.produto_id and self.usuario_id:
            comprou = ItemPedido.objects.filter(
                produto_id=self.produto_id,
                pedido__comprador_id=self.usuario_id,
                pedido__status__in=Pedido.STATUS_CONCLUIDOS,
            ).exists()
            if not comprou:
                erros['produto'] = (
                    'Só é possível avaliar um produto comprado em um pedido '
                    'concluído (pago ou enviado).'
                )
        if erros:
            raise ValidationError(erros)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.nota}/5 em {self.produto} por {self.usuario}'
