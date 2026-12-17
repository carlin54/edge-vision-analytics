from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from events.views import (
    AlertRuleViewSet,
    AnalyticsProfileViewSet,
    CameraViewSet,
    CaptureRouteViewSet,
    DatasetViewSet,
    DeviceViewSet,
    EngineFileViewSet,
    EventViewSet,
    FrameCaptureViewSet,
    ModelRecordViewSet,
    ModelVersionDownloadView,
    TrainingJobViewSet,
    annotations_view,
    base_models_list,
    capture_upload,
    health,
    test_ingest,
    test_reset,
    test_seed,
)

router = DefaultRouter()
router.register(r"cameras", CameraViewSet)
router.register(r"devices", DeviceViewSet)
router.register(r"analytics-profiles", AnalyticsProfileViewSet)
router.register(r"events", EventViewSet)
router.register(r"captures", FrameCaptureViewSet)
router.register(r"datasets", DatasetViewSet)
router.register(r"models", ModelRecordViewSet)
router.register(r"engines", EngineFileViewSet)
router.register(r"training-jobs", TrainingJobViewSet)
router.register(r"alerts", AlertRuleViewSet)
router.register(r"capture-routes", CaptureRouteViewSet)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include(router.urls)),
    path("api/models/<int:model_pk>/versions/<int:version>/download/", ModelVersionDownloadView.as_view({"get": "retrieve"})),
    path("api/captures/upload/", capture_upload),
    path("api/annotations/<int:image_id>/", annotations_view),
    path("api/base-models/", base_models_list),
    path("api/health/", health),
    path("api/test/reset", test_reset),
    path("api/test/seed", test_seed),
    path("api/test/ingest", test_ingest),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
