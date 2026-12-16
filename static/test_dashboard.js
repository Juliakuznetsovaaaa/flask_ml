const elements = {
    button: document.getElementById('runTests'),
    status: document.getElementById('testStatus'),
    duration: document.getElementById('testDuration'),
    exitCode: document.getElementById('testExitCode'),
    output: document.getElementById('testOutput'),
    lastRun: document.getElementById('lastRun'),
    suiteGrid: document.getElementById('suiteGrid'),
};

function formatDate(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU');
}

function renderResult(result) {
    const labels = {
        not_started: 'Ещё не запускались',
        running: 'Выполняются…',
        passed: 'Пройдены',
        failed: 'Есть ошибки',
        error: 'Ошибка запуска',
    };
    elements.status.textContent = labels[result.status] || result.status || '—';
    elements.status.className = `status status-${result.status || 'neutral'}`;
    elements.duration.textContent = result.duration_seconds == null
        ? '—'
        : `${result.duration_seconds} с`;
    elements.exitCode.textContent = result.exit_code == null ? '—' : result.exit_code;
    elements.output.textContent = result.output || 'Нет вывода.';
    elements.lastRun.textContent = result.finished_at
        ? `Последний запуск: ${formatDate(result.finished_at)}`
        : 'Запусков пока не было';
    renderSuites(result.suites || []);
}

function renderSuites(suites) {
    elements.suiteGrid.replaceChildren();
    const labels = {
        not_started: 'Не запускался',
        running: 'Выполняется',
        passed: 'Пройден',
        failed: 'Есть ошибки',
        error: 'Ошибка запуска',
    };

    suites.forEach((suite) => {
        const card = document.createElement('article');
        card.className = 'suite-card';

        const heading = document.createElement('div');
        heading.className = 'suite-heading';
        const title = document.createElement('h3');
        title.textContent = suite.title;
        const status = document.createElement('span');
        status.className = `suite-status suite-status-${suite.status || 'not_started'}`;
        status.textContent = labels[suite.status] || suite.status || '—';
        heading.append(title, status);

        const description = document.createElement('p');
        description.className = 'suite-description';
        description.textContent = suite.description;

        const metrics = document.createElement('div');
        metrics.className = 'suite-metrics';
        metrics.innerHTML = `
            <span>Всего: <strong>${suite.total ?? '—'}</strong></span>
            <span>Пройдено: <strong>${suite.passed_count ?? '—'}</strong></span>
            <span>Ошибки: <strong>${suite.failed ?? '—'}</strong></span>
            <span>Время: <strong>${suite.duration_seconds == null ? '—' : `${suite.duration_seconds} с`}</strong></span>
        `;

        card.append(heading, description, metrics);
        elements.suiteGrid.appendChild(card);
    });
}

async function loadStatus() {
    const response = await fetch('/api/tests/status', { cache: 'no-store' });
    const result = await response.json();
    renderResult(result);
}

async function runTests() {
    elements.button.disabled = true;
    renderResult({ status: 'running', output: 'Тесты выполняются…' });
    try {
        const response = await fetch('/api/tests/run', { method: 'POST' });
        const result = await response.json();
        renderResult(result);
    } catch (error) {
        renderResult({ status: 'error', output: `Ошибка соединения: ${error.message}` });
    } finally {
        elements.button.disabled = false;
    }
}

elements.button.addEventListener('click', runTests);
loadStatus().catch((error) => {
    renderResult({ status: 'error', output: `Не удалось получить статус: ${error.message}` });
});
