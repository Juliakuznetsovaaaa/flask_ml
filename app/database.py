"""SQLite-хранилище истории предсказаний."""

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


DEFAULT_DATABASE_PATH = (
    Path(__file__).resolve().parent.parent / 'data' / 'predictions.db'
)
DATABASE_PATH = Path(os.getenv('DATABASE_PATH', str(DEFAULT_DATABASE_PATH)))


def get_connection() -> sqlite3.Connection:
    """Открывает соединение с базой и включает возврат строк по именам полей."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(DATABASE_PATH), timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    """Создаёт таблицу истории при запуске приложения."""
    with get_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS predictions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT,
                image_format TEXT NOT NULL,
                predicted_class_index INTEGER NOT NULL,
                predicted_class TEXT NOT NULL,
                confidence REAL NOT NULL,
                predictions_json TEXT NOT NULL,
                processing_time_ms REAL NOT NULL,
                expected_class TEXT,
                is_correct INTEGER,
                preview_data TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        columns = {
            row['name'] for row in connection.execute('PRAGMA table_info(predictions)')
        }
        if 'expected_class' not in columns:
            connection.execute('ALTER TABLE predictions ADD COLUMN expected_class TEXT')
        if 'is_correct' not in columns:
            connection.execute('ALTER TABLE predictions ADD COLUMN is_correct INTEGER')
        if 'preview_data' not in columns:
            connection.execute('ALTER TABLE predictions ADD COLUMN preview_data TEXT')
        connection.commit()


def save_prediction(
    *,
    filename: Optional[str],
    image_format: str,
    predictions: list[float],
    predicted_class_index: int,
    predicted_class: str,
    confidence: float,
    processing_time_ms: float,
    expected_class: Optional[str],
    is_correct: Optional[bool],
    preview_data: Optional[str] = None,
) -> int:
    """Сохраняет результат и возвращает идентификатор записи."""
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO predictions (
                filename,
                image_format,
                predicted_class_index,
                predicted_class,
                confidence,
                predictions_json,
                processing_time_ms,
                expected_class,
                is_correct,
                preview_data,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                filename,
                image_format,
                predicted_class_index,
                predicted_class,
                confidence,
                json.dumps(predictions),
                processing_time_ms,
                expected_class,
                None if is_correct is None else int(is_correct),
                preview_data,
                created_at,
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)


def find_prediction_by_filename(filename: Optional[str]) -> Optional[dict[str, Any]]:
    """Возвращает последний сохранённый результат для имени файла."""
    if not filename:
        return None

    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT
                id,
                filename,
                image_format,
                predicted_class_index,
                predicted_class,
                confidence,
                predictions_json,
                processing_time_ms,
                expected_class,
                is_correct,
                preview_data,
                created_at
            FROM predictions
            WHERE filename = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (filename,),
        ).fetchone()

    if row is None:
        return None

    item = dict(row)
    item['predictions'] = json.loads(item.pop('predictions_json'))
    if item['is_correct'] is not None:
        item['is_correct'] = bool(item['is_correct'])
    return item


def update_prediction_preview(prediction_id: int, preview_data: str) -> None:
    """Добавляет миниатюру к старой записи, созданной до появления этой функции."""
    with get_connection() as connection:
        connection.execute(
            'UPDATE predictions SET preview_data = ? WHERE id = ?',
            (preview_data, prediction_id),
        )
        connection.commit()


def list_predictions(limit: int = 20) -> list[dict[str, Any]]:
    """Возвращает последние результаты, начиная с самых новых."""
    safe_limit = max(1, min(int(limit), 100))
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                id,
                filename,
                image_format,
                predicted_class_index,
                predicted_class,
                confidence,
                predictions_json,
                processing_time_ms,
                expected_class,
                is_correct,
                preview_data,
                created_at
            FROM predictions
            ORDER BY id DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()

    result = []
    for row in rows:
        item = dict(row)
        item['predictions'] = json.loads(item.pop('predictions_json'))
        if item['is_correct'] is not None:
            item['is_correct'] = bool(item['is_correct'])
        result.append(item)
    return result
