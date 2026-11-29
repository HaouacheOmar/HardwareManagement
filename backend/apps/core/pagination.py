from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response as res

class CustomPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 100

    def get_painated_response(self,data) : 
        return res (
            {
                'page' : self.page.number,
                'page_size' : self.page.paginator.per_page,
                'count' : self.page.paginator.count,
                'result' : data,
            }
        )