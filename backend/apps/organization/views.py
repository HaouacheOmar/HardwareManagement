from django.shortcuts import render

# Create your views here.
from rest_framework.views import APIView


class LoginAPIView(APIView):
    pass


class RefreshTokenAPIView(APIView):
    pass


class LogoutAPIView(APIView):
    pass


class CurrentEmployeAPIView(APIView):
    pass


class ChangePasswordAPIView(APIView):
    pass


class DepartementListCreateAPIView(APIView):
    pass


class DepartementDetailAPIView(APIView):
    pass


class EmployeListCreateAPIView(APIView):
    pass


class EmployeDetailAPIView(APIView):
    pass


class EmployeToggleActiveAPIView(APIView):
    pass


class EmployeResetPasswordAPIView(APIView):
    pass