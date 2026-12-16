"""Отдельный web-сервис для ручного запуска автоматических тестов."""

import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, render_template


BASE_DIR = Path(__file__).resolve().parent
TEST_SUITES = (
    {
        'id': 'unit',
        'title': 'Unit-тесты',
        'description': 'Проверяют конфигурацию приложения, endpoints и правила определения эталонного класса по имени файла.',
        'target': 'tests/unit',
    },
    {
        'id': 'api',
        'title': 'API-тесты',
        'description': 'Проверяют ответы /, /health, /predict и /history, включая обработку ошибок и кэширование результата.',
        'target': 'tests/api',
    },
    {
        'id': 'image',
        'title': 'Обработка изображений',
        'description': 'Проверяют чтение, преобразование и подготовку изображений клеточных колоний перед анализом.',
        'target': 'tests/image_processing',
    },
    {
        'id': 'ml',
        'title': 'ML-модель',
        'description': 'Проверяют загрузку модели, форму входа, вероятности классов и получение предсказания.',
        'target': 'tests/ml',
    },
)
TEST_TIMEOUT_SECONDS = int(os.getenv('TEST_TIMEOUT_SECONDS', '300'))

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / 'templates'),
    static_folder=str(BASE_DIR / 'static'),
)

run_lock = threading.Lock()
latest_run = {
    'status': 'not_started',
    'passed': None,
    'started_at': None,
    'finished_at': None,
    'duration_seconds': None,
    'exit_code': None,
    'output': 'Тесты ещё не запускались.',
    'suites': [
        {
            **suite,
            'status': 'not_started',
            'passed': None,
            'passed_count': 0,
            'failed': 0,
            'skipped': 0,
            'total': 0,
            'duration_seconds': None,
            'output': '',
        }
        for suite in TEST_SUITES
    ],
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_test_counts(output: str) -> dict:
    """Извлекает краткую статистику из итоговой строки pytest."""
    counts = {}
    for key in ('passed', 'failed', 'skipped', 'error'):
        match = re.search(rf'(\d+) {key}', output)
        counts[key] = int(match.group(1)) if match else 0
    counts['total'] = sum(counts.values())
    return counts


def _run_suite(suite: dict) -> dict:
    """Запускает один набор тестов без выполнения команд из запроса."""
    started_at = time.perf_counter()
    command = [
        sys.executable,
        '-m',
        'pytest',
        suite['target'],
        '-v',
        '--cov=app',
        '--cov-report=term-missing',
    ]
    environment = os.environ.copy()
    environment['FLASK_ENV'] = 'test'
    environment.setdefault('DATABASE_PATH', '/tmp/test-dashboard.db')

    try:
        completed = subprocess.run(
            command,
            cwd=BASE_DIR,
            env=environment,
            capture_output=True,
            text=True,
            timeout=TEST_TIMEOUT_SECONDS,
            check=False,
        )
        output = f'{completed.stdout}\n{completed.stderr}'.strip()
        # Не отдаём браузеру бесконечно большой ответ, если тест пишет много логов.
        output = output[-30000:]
        counts = _parse_test_counts(output)
        return {
            **suite,
            'status': 'passed' if completed.returncode == 0 else 'failed',
            'passed': completed.returncode == 0,
            'passed_count': counts['passed'],
            'failed': counts['failed'] + counts['error'],
            'skipped': counts['skipped'],
            'total': counts['total'],
            'duration_seconds': round(time.perf_counter() - started_at, 3),
            'exit_code': completed.returncode,
            'output': output or 'Тесты завершились без вывода.',
        }
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or '') + '\n' + (exc.stderr or '')
        return {
            **suite,
            'status': 'failed',
            'passed': False,
            'passed_count': 0,
            'failed': 0,
            'skipped': 0,
            'total': 0,
            'duration_seconds': round(time.perf_counter() - started_at, 3),
            'exit_code': None,
            'output': (
                f'Тесты превысили таймаут {TEST_TIMEOUT_SECONDS} секунд.\n'
                + output[-30000:]
            ),
        }
    except Exception as exc:
        return {
            **suite,
            'status': 'error',
            'passed': False,
            'passed_count': 0,
            'failed': 0,
            'skipped': 0,
            'total': 0,
            'duration_seconds': round(time.perf_counter() - started_at, 3),
            'exit_code': None,
            'output': f'Не удалось запустить тесты: {exc}',
        }


def _run_tests() -> dict:
    """Запускает все наборы тестов и возвращает общий и детальный результат."""
    started_at = time.perf_counter()
    started_at_iso = _utc_now()
    suites = []
    output_parts = []

    for suite in TEST_SUITES:
        suite_result = _run_suite(suite)
        suites.append(suite_result)
        output_parts.append(
            f"=== {suite_result['title']} ===\n{suite_result['output']}"
        )

    failed_suites = [suite for suite in suites if suite['status'] != 'passed']
    return {
        'status': 'failed' if failed_suites else 'passed',
        'passed': not failed_suites,
        'started_at': started_at_iso,
        'finished_at': _utc_now(),
        'duration_seconds': round(time.perf_counter() - started_at, 3),
        'exit_code': 1 if failed_suites else 0,
        'output': '\n\n'.join(output_parts),
        'suites': suites,
    }


@app.route('/')
def index():
    return render_template('test_dashboard.html')


@app.route('/health')
def health():
    return jsonify({'status': 'healthy', 'service': 'test-dashboard'})


@app.route('/api/tests/status')
def test_status():
    return jsonify(latest_run)


@app.route('/api/tests/catalog')
def test_catalog():
    return jsonify({'suites': TEST_SUITES})


@app.route('/api/tests/run', methods=['POST'])
def run_tests():
    global latest_run

    if not run_lock.acquire(blocking=False):
        return jsonify({
            'status': 'running',
            'passed': None,
            'message': 'Тесты уже выполняются',
        }), 409

    latest_run = {
        'status': 'running',
        'passed': None,
        'started_at': _utc_now(),
        'finished_at': None,
        'duration_seconds': None,
        'exit_code': None,
        'output': 'Тесты выполняются…',
        'suites': [
            {
                **suite,
                'status': 'running',
                'passed': None,
                'passed_count': 0,
                'failed': 0,
                'skipped': 0,
                'total': 0,
                'duration_seconds': None,
                'output': '',
            }
            for suite in TEST_SUITES
        ],
    }
    try:
        latest_run = _run_tests()
        return jsonify(latest_run)
    finally:
        run_lock.release()


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.getenv('PORT', '5001')))
