const elements = {
    refresh: document.getElementById('refreshHistory'),
    totalCount: document.getElementById('totalCount'),
    correctCount: document.getElementById('correctCount'),
    wrongCount: document.getElementById('wrongCount'),
    recordCount: document.getElementById('recordCount'),
    historyBody: document.getElementById('historyBody'),
    emptyState: document.getElementById('emptyState'),
    message: document.getElementById('message'),
};

function formatPercent(value) {
    const number = Number(value);
    return Number.isFinite(number) ? `${(number * 100).toFixed(2)}%` : '—';
}

function formatDate(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU');
}

function showMessage(text) {
    elements.message.hidden = !text;
    elements.message.textContent = text || '';
}

function createCell(className = '') {
    const cell = document.createElement('td');
    if (className) cell.className = className;
    return cell;
}

function renderHistory(items) {
    elements.historyBody.replaceChildren();
    elements.emptyState.hidden = items.length > 0;
    elements.recordCount.textContent = `Показано записей: ${items.length}`;

    let correct = 0;
    let wrong = 0;
    items.forEach((item) => {
        if (item.is_correct === true) correct += 1;
        if (item.is_correct === false) wrong += 1;

        const row = document.createElement('tr');
        const imageCell = createCell('image-cell');
        if (item.preview_data) {
            const image = document.createElement('img');
            image.src = item.preview_data;
            image.alt = `Миниатюра ${item.filename || 'изображения'}`;
            image.loading = 'lazy';
            imageCell.appendChild(image);
        } else {
            imageCell.textContent = 'Нет миниатюры';
            imageCell.classList.add('no-preview');
        }

        const fileCell = createCell('file-cell');
        const fileName = document.createElement('strong');
        fileName.textContent = item.filename || 'Без имени';
        const date = document.createElement('small');
        date.textContent = formatDate(item.created_at);
        fileCell.append(fileName, date);

        const resultCell = createCell();
        resultCell.textContent = item.predicted_class || '—';

        const expectedCell = createCell();
        expectedCell.textContent = item.expected_class || 'Эталон не указан';

        const checkCell = createCell();
        const check = document.createElement('span');
        check.className = `check-badge check-${item.is_correct === true ? 'correct' : item.is_correct === false ? 'wrong' : 'unknown'}`;
        check.textContent = item.is_correct === true
            ? 'Правильно'
            : item.is_correct === false ? 'Ошибка' : 'Нет эталона';
        checkCell.appendChild(check);

        const confidenceCell = createCell();
        confidenceCell.textContent = formatPercent(item.confidence);

        const timeCell = createCell();
        timeCell.textContent = `${item.processing_time_ms ?? '—'} мс`;

        row.append(imageCell, fileCell, resultCell, expectedCell, checkCell, confidenceCell, timeCell);
        elements.historyBody.appendChild(row);
    });

    elements.totalCount.textContent = items.length;
    elements.correctCount.textContent = correct;
    elements.wrongCount.textContent = wrong;
}

async function loadHistory() {
    elements.refresh.disabled = true;
    showMessage('');
    try {
        const response = await fetch('/history?limit=100', { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error(data.error || 'Не удалось загрузить историю');
        renderHistory(data.items || []);
    } catch (error) {
        showMessage(error.message || 'Ошибка загрузки истории');
    } finally {
        elements.refresh.disabled = false;
    }
}

elements.refresh.addEventListener('click', loadHistory);
loadHistory();
