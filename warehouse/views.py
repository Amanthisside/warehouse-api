from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.exceptions import NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import CanOperateStock, CanViewDashboard
from config.docs import ErrorSerializer

from . import reports, services
from .models import Location, Pallet, Shuttle
from .serializers import (
    DashboardSerializer,
    LoadPalletSerializer,
    PaginatedActivitySerializer,
    PalletDetailSerializer,
    PalletSerializer,
    ShuttleSerializer,
    StockChangeSerializer,
    WarehouseMapSerializer,
)

NOT_SIGNED_IN = OpenApiResponse(ErrorSerializer, description='Not signed in or session ended.')
WRONG_ROLE = OpenApiResponse(ErrorSerializer, description='Your role cannot do this.')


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
    @extend_schema(
        tags=['Warehouse'],
        summary='Floor map',
        description='All 25 cells with the pallet stored in each, plus occupied and free counts. '
        'The UI polls this every 3 seconds.',
        responses={200: WarehouseMapSerializer, 401: NOT_SIGNED_IN},
    )
    def get(self, request):
        return Response(build_map())


class LoadPalletView(APIView):
    permission_classes = [CanOperateStock]

    @extend_schema(
        tags=['Warehouse'],
        summary='Load a pallet',
        description='Palletises at A1 and moves the pallet to a free storage location. Pallet number and '
        'barcode must not belong to a pallet already in the warehouse. Technicians and admins only.',
        request=LoadPalletSerializer,
        responses={
            201: StockChangeSerializer,
            400: OpenApiResponse(description='Validation errors per field, or A1 chosen as the destination.'),
            401: NOT_SIGNED_IN,
            403: WRONG_ROLE,
            409: OpenApiResponse(ErrorSerializer, description='The location was taken by another operator.'),
        },
    )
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

    @extend_schema(
        tags=['Warehouse'],
        summary='Unload a pallet',
        description='Returns the pallet at the location to A1. The pallet leaves warehouse stock and the '
        'location becomes free. Technicians and admins only.',
        parameters=[
            OpenApiParameter('label', str, OpenApiParameter.PATH, description='Storage location, such as B2.')
        ],
        request=None,
        responses={
            200: StockChangeSerializer,
            400: OpenApiResponse(description='A1 or an unknown location.'),
            401: NOT_SIGNED_IN,
            403: WRONG_ROLE,
            404: OpenApiResponse(ErrorSerializer, description='There is no pallet at that location.'),
        },
    )
    def post(self, request, label):
        pallet = services.unload_pallet(user=request.user, location_label=label.strip().upper())
        return Response(
            {
                'detail': f'Pallet {pallet.pallet_number} was returned to A1 and removed from stock.',
                'pallet': PalletSerializer(pallet).data,
                'summary': build_map()['summary'],
            }
        )


@extend_schema_view(
    get=extend_schema(
        tags=['Warehouse'],
        summary='List pallets',
        description='Pallets in stock by default. Results are paginated.',
        parameters=[
            OpenApiParameter('status', str, enum=['stored', 'unloaded'], description='Defaults to stored.'),
            OpenApiParameter(
                'search', str, description='Matches pallet number, barcode, product or exact location.'
            ),
            OpenApiParameter(
                'ordering',
                str,
                enum=[
                    'loaded_at', '-loaded_at', 'location', '-location', 'pallet_number',
                    '-pallet_number', 'product', '-product', 'quantity', '-quantity',
                ],
                description='Defaults to -loaded_at.',
            ),
            OpenApiParameter('page', int),
            OpenApiParameter('page_size', int, description='Up to 100. Defaults to 20.'),
        ],
        responses={401: NOT_SIGNED_IN},
    )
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


@extend_schema_view(
    get=extend_schema(
        tags=['Warehouse'],
        summary='Pallet with history',
        description='One pallet with its load event and, if it was unloaded, its unload event.',
        responses={401: NOT_SIGNED_IN, 404: OpenApiResponse(ErrorSerializer, description='No such pallet.')},
    )
)
class PalletDetailView(generics.RetrieveAPIView):
    serializer_class = PalletDetailSerializer
    queryset = Pallet.objects.select_related('location', 'loaded_by', 'unloaded_by')


class ActivityListView(APIView):
    permission_classes = [CanViewDashboard]

    @extend_schema(
        tags=['Dashboard'],
        summary='Activity log',
        description='Every load and unload, newest first, built from the pallet records. '
        'Auditors and admins only.',
        parameters=[OpenApiParameter('page', int), OpenApiParameter('page_size', int)],
        responses={200: PaginatedActivitySerializer, 401: NOT_SIGNED_IN, 403: WRONG_ROLE},
    )
    def get(self, request):
        paginator = StandardPagination()
        page = paginator.paginate_queryset(reports.activity_queryset(), request, view=self)
        return paginator.get_paginated_response(reports.describe_activity(page))


class ShuttleView(APIView):
    @extend_schema(
        tags=['Shuttle'],
        summary='Shuttle status',
        description='Identifier, status and battery percentage, read from the database.',
        responses={
            200: ShuttleSerializer,
            401: NOT_SIGNED_IN,
            404: OpenApiResponse(ErrorSerializer, description='No shuttle has been registered.'),
        },
    )
    def get(self, request):
        shuttle = Shuttle.objects.first()
        if shuttle is None:
            raise NotFound('No shuttle has been registered yet.')
        return Response(ShuttleSerializer(shuttle).data)


class DashboardView(APIView):
    permission_classes = [CanViewDashboard]

    @extend_schema(
        tags=['Dashboard'],
        summary='Dashboard data',
        description='Current counts, 7 days of occupancy history and the latest activity. A day value is '
        'the number of occupied storage locations at the end of that day, rebuilt from each pallet load and '
        'unload times. Today is live. Auditors and admins only.',
        responses={200: DashboardSerializer, 401: NOT_SIGNED_IN, 403: WRONG_ROLE},
    )
    def get(self, request):
        return Response(
            {
                'current': reports.current_summary(),
                'history': reports.occupancy_history(),
                'recent_activity': reports.recent_activity(),
            }
        )
