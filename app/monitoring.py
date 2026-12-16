"""Метрики приложения в формате Prometheus."""

import time

from flask import Response, g, request
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)


HTTP_REQUESTS = Counter(
    'flask_ml_http_requests_total',
    'Количество HTTP-запросов к Flask ML приложению',
    ['method', 'endpoint', 'status'],
)
HTTP_ERRORS = Counter(
    'flask_ml_http_errors_total',
    'Количество HTTP-ответов с ошибками',
    ['endpoint', 'status'],
)
HTTP_LATENCY = Histogram(
    'flask_ml_http_request_duration_seconds',
    'Время обработки HTTP-запроса в секундах',
    ['method', 'endpoint'],
)
PREDICTIONS = Counter(
    'flask_ml_predictions_total',
    'Количество выполненных предсказаний',
    ['image_format', 'predicted_class'],
)
MODEL_LOADED = Gauge(
    'flask_ml_model_loaded',
    'Состояние загрузки ML-модели: 1 загружена, 0 не загружена',
)
MODEL_LOADED.set(0)


def _endpoint_name() -> str:
    rule = getattr(request, 'url_rule', None)
    return rule.rule if rule is not None else request.path


def register_metrics(app) -> None:
    """Подключает middleware и endpoint /metrics к Flask-приложению."""
    if getattr(app, '_flask_ml_metrics_registered', False):
        return

    app._flask_ml_metrics_registered = True

    @app.before_request
    def start_request_timer():
        g.flask_ml_request_started_at = time.perf_counter()

    @app.after_request
    def record_request_metrics(response):
        if request.path == '/metrics':
            return response

        endpoint = _endpoint_name()
        status = str(response.status_code)
        duration = time.perf_counter() - getattr(
            g, 'flask_ml_request_started_at', time.perf_counter()
        )
        HTTP_REQUESTS.labels(request.method, endpoint, status).inc()
        HTTP_LATENCY.labels(request.method, endpoint).observe(duration)
        if response.status_code >= 400:
            HTTP_ERRORS.labels(endpoint, status).inc()
        return response

    @app.route('/metrics', methods=['GET'])
    def metrics():
        return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


def set_model_loaded(is_loaded: bool) -> None:
    MODEL_LOADED.set(1 if is_loaded else 0)


def record_prediction(image_format: str, predicted_class: str) -> None:
    PREDICTIONS.labels(image_format, predicted_class).inc()
