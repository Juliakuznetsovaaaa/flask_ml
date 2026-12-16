import base64
import binascii
import io
import logging
import re
import time
from pathlib import Path
from typing import Optional

from flask import jsonify, render_template, request
from flask.wrappers import Response
from PIL import Image, ImageFile, UnidentifiedImageError
from werkzeug.exceptions import RequestEntityTooLarge

import tensorflow as tf
import numpy as np

from app import app
from app.database import (
    find_prediction_by_filename,
    init_db,
    list_predictions,
    save_prediction,
    update_prediction_preview,
)
from app.monitoring import record_prediction, set_model_loaded

logger = logging.getLogger(__name__)

# Разрешаем безопасную загрузку недокачанных потоков только после того,
# как Pillow проверит фактический формат файла.
ImageFile.LOAD_TRUNCATED_IMAGES = False

MODEL_PATH = Path(__file__).resolve().parent / 'models' / 'classification_model.h5'
ALLOWED_FORMATS = {'JPEG', 'PNG', 'TIFF'}
MAX_UPLOAD_BYTES = app.config['MAX_UPLOAD_BYTES']
CLASS_LABELS = ['Есть дифференцировка', 'Нет дифференцировки']
MODEL_INPUT_SHAPE = [1, 299, 299, 3]

init_db()

# Глобальная переменная модели. Модель загружается один раз при старте.
model = None


class ImageRequestError(Exception):
    """Ошибка входных данных, которую можно безопасно показать клиенту."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def error_response(message: str, status_code: int) -> tuple[Response, int]:
    """Возвращает единый формат ошибки API."""
    return jsonify({'success': False, 'error': message}), status_code


def load_model():
    """Загружает модель классификации из каталога приложения."""
    global model
    try:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(f'Файл модели не найден: {MODEL_PATH}')

        model = tf.keras.models.load_model(str(MODEL_PATH), compile=False)
        set_model_loaded(True)
        logger.info('Модель загружена: %s', MODEL_PATH)
    except Exception as e:
        set_model_loaded(False)
        logger.exception('Ошибка загрузки модели')
        raise e


def preprocess_image(image):
    """Приводит изображение к RGB и размеру, который ожидает модель."""
    try:
        rgb_image = image.convert('RGB').resize((299, 299), Image.Resampling.LANCZOS)
        image_array = np.asarray(rgb_image, dtype=np.float32) / 255.0
        return np.expand_dims(image_array, axis=0)
    except Exception as e:
        logger.exception('Ошибка предобработки изображения')
        raise ImageRequestError('Не удалось подготовить изображение к анализу') from e


def _read_base64_image(value: str) -> bytes:
    """Декодирует data URL или обычную base64-строку с ограничением размера."""
    if not isinstance(value, str) or not value.strip():
        raise ImageRequestError('Поле image должно содержать изображение в base64')

    image_data = value.strip()
    if image_data.startswith('data:'):
        try:
            header, image_data = image_data.split(',', 1)
        except ValueError as exc:
            raise ImageRequestError('Некорректный формат data URL изображения') from exc
        if ';base64' not in header.lower():
            raise ImageRequestError('Изображение должно передаваться в формате base64')

    # Пробелы и переносы строк не несут данных и иногда появляются при
    # копировании base64 из внешних инструментов.
    image_data = ''.join(image_data.split())
    try:
        raw = base64.b64decode(image_data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageRequestError('Поле image содержит некорректные данные base64') from exc

    if not raw:
        raise ImageRequestError('Передано пустое изображение')
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImageRequestError(
            f'Размер изображения превышает допустимый лимит {MAX_UPLOAD_BYTES // (1024 * 1024)} МБ',
            413,
        )
    return raw


def _read_uploaded_image() -> tuple[bytes, Optional[str]]:
    """Читает изображение из multipart/form-data или JSON base64."""
    if request.files:
        uploaded_file = request.files.get('image') or request.files.get('file')
        if uploaded_file is None or not uploaded_file.filename:
            raise ImageRequestError('В запросе не найден файл в поле image')

        raw = uploaded_file.stream.read(MAX_UPLOAD_BYTES + 1)
        if len(raw) > MAX_UPLOAD_BYTES:
            raise ImageRequestError(
                f'Размер изображения превышает допустимый лимит {MAX_UPLOAD_BYTES // (1024 * 1024)} МБ',
                413,
            )
        return raw, uploaded_file.filename

    if request.is_json:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ImageRequestError('Тело JSON-запроса должно быть объектом с полем image')
        if 'image' not in data:
            raise ImageRequestError('Не передано обязательное поле image')
        filename = data.get('filename') if isinstance(data.get('filename'), str) else None
        return _read_base64_image(data['image']), filename

    raise ImageRequestError(
        'Используйте JSON с полем image или multipart/form-data с полем image'
    )


def expected_class_from_filename(filename: Optional[str]) -> Optional[str]:
    """Определяет эталон по токену od или ctrl в имени файла."""
    if not filename:
        return None

    normalized = filename.lower()
    if re.search(r'(?<![a-zа-я])od(?![a-zа-я])', normalized):
        return CLASS_LABELS[0]
    if re.search(r'(?<![a-zа-я])ctrl(?![a-zа-я])', normalized):
        return CLASS_LABELS[1]
    return None


def _open_and_validate_image(raw: bytes) -> tuple[Image.Image, str]:
    """Проверяет сигнатуру и читаемость изображения средствами Pillow."""
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            image_format = (probe.format or '').upper()
            if image_format not in ALLOWED_FORMATS:
                allowed = ', '.join(sorted(ALLOWED_FORMATS))
                raise ImageRequestError(
                    f'Неподдерживаемый формат изображения. Разрешены: {allowed}',
                    415,
                )
            probe.verify()

        image = Image.open(io.BytesIO(raw))
        image.load()
        return image.convert('RGB'), image_format
    except ImageRequestError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ImageRequestError(
            'Файл не является корректным изображением JPEG, PNG или TIFF'
        ) from exc


def _image_to_data_uri(image: Image.Image) -> str:
    """Преобразует изображение в формат, который отображается во frontend."""
    buffered_original = io.BytesIO()
    image.save(buffered_original, format='JPEG', quality=95)
    return (
        'data:image/jpeg;base64,'
        + base64.b64encode(buffered_original.getvalue()).decode('ascii')
    )


def _image_to_preview_data_uri(image: Image.Image) -> str:
    """Создаёт компактную миниатюру для страницы истории базы данных."""
    preview = image.copy()
    preview.thumbnail((320, 320), Image.Resampling.LANCZOS)
    buffered_preview = io.BytesIO()
    preview.save(buffered_preview, format='JPEG', quality=82, optimize=True)
    return (
        'data:image/jpeg;base64,'
        + base64.b64encode(buffered_preview.getvalue()).decode('ascii')
    )


def _cached_prediction_response(
    cached_prediction: dict,
    image: Image.Image,
    image_format: str,
    filename: str,
) -> dict:
    """Формирует ответ API для результата, найденного в SQLite."""
    return {
        'success': True,
        'cached': True,
        'cache_message': 'Результат взят из базы данных по имени файла',
        'predictions': cached_prediction['predictions'],
        'processed_shape': MODEL_INPUT_SHAPE,
        'original_image': _image_to_data_uri(image),
        'image_format': image_format,
        'predicted_class_index': cached_prediction['predicted_class_index'],
        'predicted_class': cached_prediction['predicted_class'],
        'confidence': cached_prediction['confidence'],
        'processing_time_ms': cached_prediction['processing_time_ms'],
        'history_id': cached_prediction['id'],
        'expected_class': cached_prediction['expected_class'],
        'is_correct': cached_prediction['is_correct'],
        'filename': filename,
    }


@app.route('/predict', methods=['POST'])
def predict():
    started_at = time.perf_counter()
    try:
        image_bytes, filename = _read_uploaded_image()
        image, image_format = _open_and_validate_image(image_bytes)

        # Если файл с таким именем уже анализировался, повторно модель не
        # запускаем: возвращаем сохранённый результат из SQLite.
        if filename:
            cached_prediction = find_prediction_by_filename(filename)
            if cached_prediction is not None:
                if not cached_prediction.get('preview_data'):
                    cached_prediction['preview_data'] = _image_to_preview_data_uri(image)
                    update_prediction_preview(
                        cached_prediction['id'],
                        cached_prediction['preview_data'],
                    )
                record_prediction(image_format, cached_prediction['predicted_class'])
                return jsonify(_cached_prediction_response(
                    cached_prediction,
                    image,
                    image_format,
                    filename,
                ))

        if model is None:
            return error_response('Модель ещё не загружена. Повторите запрос позже', 503)

        processed_image = preprocess_image(image)
        prediction = model.predict(processed_image, verbose=0)
        results = [float(value) for value in prediction.tolist()[0]]
        predicted_class_index = int(np.argmax(results))
        predicted_class = (
            CLASS_LABELS[predicted_class_index]
            if predicted_class_index < len(CLASS_LABELS)
            else f'Класс {predicted_class_index}'
        )
        confidence = results[predicted_class_index]
        expected_class = expected_class_from_filename(filename)
        is_correct = (
            expected_class is not None and predicted_class == expected_class
            if expected_class is not None
            else None
        )
        processing_time_ms = round((time.perf_counter() - started_at) * 1000, 3)
        preview_data = _image_to_preview_data_uri(image)

        history_id = save_prediction(
            filename=filename,
            image_format=image_format,
            predictions=results,
            predicted_class_index=predicted_class_index,
            predicted_class=predicted_class,
            confidence=confidence,
            processing_time_ms=processing_time_ms,
            expected_class=expected_class,
            is_correct=is_correct,
            preview_data=preview_data,
        )
        record_prediction(image_format, predicted_class)

        response_data = {
            'success': True,
            'cached': False,
            'predictions': results,
            'processed_shape': list(processed_image.shape),
            'original_image': _image_to_data_uri(image),
            'image_format': image_format,
            'predicted_class_index': predicted_class_index,
            'predicted_class': predicted_class,
            'confidence': confidence,
            'processing_time_ms': processing_time_ms,
            'history_id': history_id,
            'expected_class': expected_class,
            'is_correct': is_correct,
        }
        if filename:
            response_data['filename'] = filename
        return jsonify(response_data)
    except ImageRequestError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception:
        logger.exception('Ошибка при выполнении предсказания')
        return error_response('Внутренняя ошибка при обработке изображения', 500)

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/database')
def database_page():
    """Страница просмотра истории предсказаний из SQLite."""
    return render_template('database.html')


@app.route('/health')
def health():
    """Проверка доступности API и состояния ML-модели."""
    model_info = {}
    if model is not None:
        try:
            if hasattr(model, 'input_shape'):
                model_info['input_shape'] = list(model.input_shape)
            if hasattr(model, 'layers'):
                model_info['layers'] = len(model.layers)
        except Exception as e:
            logger.warning('Не удалось прочитать сведения о модели: %s', e)

    return jsonify({
        'status': 'healthy',
        'model_loaded': model is not None,
        'model_info': model_info,
        'accepted_formats': sorted(ALLOWED_FORMATS),
        'max_upload_bytes': MAX_UPLOAD_BYTES,
    })


@app.route('/history', methods=['GET'])
def history():
    """Возвращает последние результаты классификации из SQLite."""
    raw_limit = request.args.get('limit', '20')
    try:
        limit = int(raw_limit)
    except ValueError:
        return error_response('Параметр limit должен быть целым числом', 400)

    if limit < 1 or limit > 100:
        return error_response('Параметр limit должен быть в диапазоне от 1 до 100', 400)

    try:
        items = list_predictions(limit)
        return jsonify({'success': True, 'count': len(items), 'items': items})
    except Exception:
        logger.exception('Ошибка чтения истории предсказаний')
        return error_response('Не удалось получить историю предсказаний', 500)


@app.errorhandler(RequestEntityTooLarge)
def handle_request_entity_too_large(_error):
    """Единый ответ, если ограничение Flask превышено до обработки route."""
    return error_response(
        f'Размер запроса превышает допустимый лимит {MAX_UPLOAD_BYTES // (1024 * 1024)} МБ',
        413,
    )
