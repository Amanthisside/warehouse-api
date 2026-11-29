from django.db.models import Q
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import CanOperateStock, CanViewDashboard

from . import reports, services
from .models import Location, Movement, Pallet, Shuttle
from .serializers import (
    LoadPalletSerializer,
    MovementSerializer,
    PalletDetailSerializer,
    PalletSerializer,
    ShuttleSerializer,
)


class StandardPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


def build_map():
    stored = {
        pallet.location_id: pallet
        for pallet in Pallet.objects.filter(status=Pallet.Status.STORED).select_related(
            'location', 'loaded_by'
        )
    }
    cells = []
    occupied = 0
    for location in Location.objects.all():
        pallet = stored.get(location.id)
        if pallet:
            occupied += 1
        cells.append(
            {
                'label': location.label,
                'column': location.column,
                'row': location.row,
                'kind': location.kind,
                'pallet': PalletSerializer(pallet).data if pallet else None,
            }
        )
    capacity = sum(1 for cell in cells if cell['kind'] == Location.Kind.STORAGE)
    return {
        'cells': cells,
        'summary': {'occupied': occupied, 'free': capacity - occupied, 'total_storage': capacity},
        'server_time': timezone.now(),
    }


class MapView(APIView):
    def get(self, request):
        return Response(build_map())


class LoadPalletView(APIView):
    permission_classes = [CanOperateStock]

    def post(self, request):
        serializer = LoadPalletSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        pallet = services.load_pallet(
            user=request.user,
            pallet_number=data['pallet_number'],
            barcode=data['barcode'],
            product=data['product'],
            quantity=data['quantity'],
            location_label=data['location'],
        )
        return Response(
            {
                'detail': f'Pallet {pallet.pallet_number} was loaded to {pallet.location.label}.',
                'pallet': PalletSerializer(pallet).data,
                'summary': build_map()['summary'],
            },
            status=status.HTTP_201_CREATED,
        )


class UnloadPalletView(APIView):
    permission_classes = [CanOperateStock]

    def post(self, request, label):
        pallet = services.unload_pallet(user=request.user, location_label=label.strip().upper())
        return Response(
            {
                'detail': f'Pallet {pallet.pallet_number} was returned to A1 and removed from stock.',
                'pallet': PalletSerializer(pallet).data,
                'summary': build_map()['summary'],
            }
        )


class PalletListView(generics.ListAPIView):
    serializer_class = PalletSerializer
    pagination_class = StandardPagination
    ORDERING_FIELDS = {
        'loaded_at': 'loaded_at',
        'location': 'location__label',
        'pallet_number': 'pallet_number',
        'product': 'product',
        'quantity': 'quantity',
    }

    def get_queryset(self):
        params = self.request.query_params
        queryset = Pallet.objects.select_related('location', 'loaded_by', 'unloaded_by')

        status_filter = params.get('status', Pallet.Status.STORED)
        if status_filter in Pallet.Status.values:
            queryset = queryset.filter(status=status_filter)

        search = params.get('search', '').strip()
        if search:
            queryset = queryset.filter(
                Q(pallet_number__icontains=search)
                | Q(barcode__icontains=search)
                | Q(product__icontains=search)
                | Q(location__label__iexact=search)
            )

        ordering = params.get('ordering', '-loaded_at')
        field = self.ORDERING_FIELDS.get(ordering.lstrip('-'))
        if field:
            queryset = queryset.order_by(('-' if ordering.startswith('-') else '') + field, 'id')
        return queryset


class PalletDetailView(generics.RetrieveAPIView):
    serializer_class = PalletDetailSerializer
    queryset = Pallet.objects.select_related('location', 'loaded_by', 'unloaded_by').prefetch_related(
        'movements__location', 'movements__performed_by', 'movements__pallet'
    )


class MovementListView(generics.ListAPIView):
    serializer_class = MovementSerializer
    permission_classes = [CanViewDashboard]
    pagination_class = StandardPagination
    queryset = Movement.objects.select_related('pallet', 'location', 'performed_by')


class ShuttleView(APIView):
    def get(self, request):
        shuttle = Shuttle.objects.first()
        if shuttle is None:
            raise NotFound('No shuttle has been registered yet.')
        return Response(ShuttleSerializer(shuttle).data)


class DashboardView(APIView):
    permission_classes = [CanViewDashboard]

    def get(self, request):
        recent = Movement.objects.select_related('pallet', 'location', 'performed_by')[:10]
        return Response(
            {
                'current': reports.current_summary(),
                'history': reports.occupancy_history(),
                'recent_movements': MovementSerializer(recent, many=True).data,
            }
        )
