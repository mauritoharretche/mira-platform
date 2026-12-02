from system.health import database_ready
from system.observability import event
from rest_framework.response import Response
from rest_framework.views import APIView


class LivenessView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def get(self, request):
        return Response({"status": "ok"})


class ReadinessView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def get(self, request):
        ready = database_ready()
        event("database_probe", outcome="available" if ready else "unavailable")
        response = Response({"status": "ok" if ready else "unavailable"}, status=200 if ready else 503)
        response["Cache-Control"] = "no-store"
        return response
