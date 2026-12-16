"""Отдельный web-сервис для ручного запуска автоматических тестов."""

import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, render_template


BASE_DIR = Path(__file__).resolve().parent
TEST_TARGETS = (
    'tests/unit',
    'tests/api',
    'tests/image_processing',
    'tests/ml',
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
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_tests() -> dict:
    """Запускает фиксированный набор тестов без выполнения команд из запроса."""
    started_at = time.perf_counter()
    started_at_iso = _utc_now()
    command = [
        sys.executable,
        '-m',
        'pytest',
        *TEST_TARGETS,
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
        status = 'passed' if completed.returncode == 0 else 'failed'
        return {
            'status': status,
            'passed': completed.returncode == 0,
            'started_at': started_at_iso,
            'finished_at': _utc_now(),
            'duration_seconds': round(time.perf_counter() - started_at, 3),
            'exit_code': completed.returncode,
            'output': output or 'Тесты завершились без вывода.',
        }
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or '') + '\n' + (exc.stderr or '')
        return {
            'status': 'failed',
            'passed': False,
            'started_at': started_at_iso,
            'finished_at': _utc_now(),
            'duration_seconds': round(time.perf_counter() - started_at, 3),
            'exit_code': None,
            'output': (
                f'Тесты превысили таймаут {TEST_TIMEOUT_SECONDS} секунд.\n'
                + output[-30000:]
            ),
        }
    except Exception as exc:
        return {
            'status': 'error',
            'passed': False,
            'started_at': started_at_iso,
            'finished_at': _utc_now(),
            'duration_seconds': round(time.perf_counter() - started_at, 3),
            'exit_code': None,
            'output': f'Не удалось запустить тесты: {exc}',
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
    }
    try:
        latest_run = _run_tests()
        return jsonify(latest_run)
    finally:
        run_lock.release()


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.getenv('PORT', '5001')))
