"""Pagination REST commune à toutes les listes de l'API."""

from __future__ import annotations

from typing import Any

from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


class StandardResultsSetPagination(PageNumberPagination):
    """Enveloppe uniforme : count, page, page_size, next, previous, results."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response(self, data: list[Any]) -> Response:
        return Response(
            {
                "count": self.page.paginator.count,
                "page": self.page.number,
                "page_size": self.get_page_size(self.request),
                "num_pages": self.page.paginator.num_pages,
                "next": self.get_next_link(),
                "previous": self.get_previous_link(),
                "results": data,
            }
        )

    def get_paginated_response_schema(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "object",
            "required": ["count", "results"],
            "properties": {
                "count": {"type": "integer", "example": 123},
                "page": {"type": "integer", "example": 1},
                "page_size": {"type": "integer", "example": 20},
                "num_pages": {"type": "integer", "example": 7},
                "next": {"type": "string", "nullable": True},
                "previous": {"type": "string", "nullable": True},
                "results": schema,
            },
        }


class PaginatedResponseMixin:
    """Helper de pagination pour les vues héritant directement d'``APIView``.

    ``APIView`` n'applique pas automatiquement la pagination de DRF : ce mixin
    évite de dupliquer la construction de l'enveloppe dans chaque application.
    """

    pagination_class = StandardResultsSetPagination

    def paginated_response(self, queryset, serializer_class, **serializer_kwargs) -> Response:
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, self.request, view=self)
        serializer = serializer_class(
            page,
            many=True,
            context={"request": self.request},
            **serializer_kwargs,
        )
        return paginator.get_paginated_response(serializer.data)
