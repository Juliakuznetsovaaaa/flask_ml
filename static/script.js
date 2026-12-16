const API_URL = '';
const DEFAULT_MAX_UPLOAD_BYTES = 8 * 1024 * 1024;

let isModelLoaded = false;
let maxUploadBytes = DEFAULT_MAX_UPLOAD_BYTES;
const elements = {};

function formatPercent(value) {
    const number = Number(value);
    return Number.isFinite(number) ? `${(number * 100).toFixed(2)}%` : '—';
}

function formatDate(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU');
}

function setMessage(text = '', type = 'error') {
    if (!text) {
        elements.message.hidden = true;
        elements.message.textContent = '';
        elements.message.className = 'message';
        return;
    }
    elements.message.hidden = false;
    elements.message.textContent = text;
    elements.message.className = `message message-${type}`;
}

function setLoading(isLoading) {
    elements.loadingOverlay.classList.toggle('is-visible', isLoading);
    elements.loadingOverlay.setAttribute('aria-hidden', String(!isLoading));
    elements.uploadBlock.classList.toggle('is-disabled', isLoading);
}

function updateHealthStatus(status, text) {
    elements.healthStatus.className = `status status-${status}`;
    elements.healthStatusText.textContent = text;
}

async function checkAPIHealth() {
    try {
        const response = await fetch(`${API_URL}/health`, { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Сервис недоступен');

        isModelLoaded = Boolean(data.model_loaded);
        maxUploadBytes = Number(data.max_upload_bytes) || DEFAULT_MAX_UPLOAD_BYTES;
        if (isModelLoaded) {
            updateHealthStatus('ready', 'API и ML-модель готовы к работе');
        } else {
            updateHealthStatus('warning', 'API доступно, модель ещё загружается');
        }
        // API может обслужить кэшированный результат даже до загрузки модели.
        return true;
    } catch (error) {
        isModelLoaded = false;
        updateHealthStatus('error', 'Сервис недоступен');
        console.error('Ошибка проверки API:', error);
        return false;
    }
}

function isSupportedImage(file) {
    const extension = file.name.toLowerCase().split('.').pop();
    return ['jpg', 'jpeg', 'png', 'tif', 'tiff'].includes(extension)
        || ['image/jpeg', 'image/png', 'image/tiff'].includes(file.type);
}

function processImage(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = async (event) => {
            try {
                const response = await fetch(`${API_URL}/predict`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ image: event.target.result, filename: file.name }),
                });
                const data = await response.json();
                if (!response.ok || !data.success) {
                    throw new Error(data.error || `Ошибка сервера: ${response.status}`);
                }
                resolve(data);
            } catch (error) {
                reject(error);
            }
        };
        reader.onerror = () => reject(new Error('Не удалось прочитать выбранный файл'));
        reader.readAsDataURL(file);
    });
}

function displayResults(result, file) {
    elements.answerImage.src = result.original_image;
    elements.answerImage.alt = `Результат анализа файла ${file.name}`;
    elements.answerText.textContent = result.predicted_class || 'Результат получен';
    elements.answerAccuracy.textContent = `Вероятность: ${formatPercent(result.confidence)}`;
    elements.resultFormat.textContent = result.image_format || '—';
    elements.resultFilename.textContent = result.filename || file.name;
    elements.resultTime.textContent = result.processing_time_ms ? `${result.processing_time_ms} мс` : '—';
    elements.resultHistoryId.textContent = result.history_id ?? '—';
    elements.resultExpected.textContent = result.expected_class || 'Не указан';
    elements.verificationStatus.textContent = result.is_correct === true
        ? 'Правильно'
        : result.is_correct === false ? 'Ошибка' : 'Эталон не указан';
    elements.verificationStatus.className = `verification verification-${result.is_correct === true ? 'correct' : result.is_correct === false ? 'wrong' : 'unknown'}`;
    elements.answerBlock.hidden = false;
}

function createCell(text) {
    const cell = document.createElement('td');
    cell.textContent = text ?? '—';
    return cell;
}

function renderHistory(items) {
    elements.historyBody.replaceChildren();
    elements.emptyHistory.hidden = items.length > 0;
    items.forEach((item) => {
        const row = document.createElement('tr');
        row.appendChild(createCell(formatDate(item.created_at)));
        row.appendChild(createCell(item.filename || 'Без имени'));
        row.appendChild(createCell(item.image_format));
        row.appendChild(createCell(item.predicted_class));
        row.appendChild(createCell(item.expected_class || '—'));
        row.appendChild(createCell(item.is_correct === true ? 'Правильно' : item.is_correct === false ? 'Ошибка' : '—'));
        row.appendChild(createCell(formatPercent(item.confidence)));
        row.appendChild(createCell(`${item.processing_time_ms} мс`));
        elements.historyBody.appendChild(row);
    });
}

async function loadHistory() {
    try {
        const response = await fetch(`${API_URL}/history?limit=20`, { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error(data.error || 'Не удалось загрузить историю');
        renderHistory(data.items || []);
    } catch (error) {
        console.error('Ошибка загрузки истории:', error);
        setMessage(error.message, 'error');
    }
}

async function loadSamples() {
    try {
        const response = await fetch('/static/examples/manifest.json', { cache: 'no-store' });
        const manifest = await response.json();
        if (!response.ok || !Array.isArray(manifest.items)) {
            throw new Error('Не удалось загрузить список примеров');
        }

        elements.sampleList.replaceChildren();
        manifest.items.forEach((item) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'sample-button';
            button.dataset.sampleUrl = `/static/examples/${encodeURIComponent(item.file)}`;
            button.dataset.sampleName = item.file;

            const icon = document.createElement('span');
            icon.className = `sample-icon ${item.expected_class.includes('Нет') ? 'sample-icon-ctrl' : ''}`;
            icon.textContent = item.expected_class.includes('Нет') ? 'CTRL' : 'OD';

            const text = document.createElement('span');
            const title = document.createElement('strong');
            title.textContent = item.label;
            const caption = document.createElement('small');
            caption.textContent = 'Нажмите для проверки';
            text.append(title, caption);
            button.append(icon, text);
            button.addEventListener('click', () => handleSample(button));
            elements.sampleList.appendChild(button);
        });
    } catch (error) {
        console.error('Ошибка загрузки примеров:', error);
        elements.sampleList.textContent = 'Примеры временно недоступны.';
    }
}

async function handleSample(button) {
    const sampleUrl = button.dataset.sampleUrl;
    const sampleName = button.dataset.sampleName || 'example.tiff';
    try {
        button.disabled = true;
        setMessage();
        const response = await fetch(sampleUrl);
        if (!response.ok) throw new Error('Не удалось загрузить демонстрационное изображение');
        const blob = await response.blob();
        const file = new File([blob], sampleName, { type: blob.type || 'image/tiff' });
        await handleFile(file);
    } catch (error) {
        setMessage(error.message || 'Не удалось загрузить пример изображения.');
    } finally {
        button.disabled = false;
    }
}

async function handleFile(file) {
    if (!file) return;
    setMessage();
    elements.selectedFile.textContent = `Выбран файл: ${file.name}`;
    elements.selectedFile.hidden = false;

    if (!isSupportedImage(file)) {
        setMessage('Выберите изображение JPEG, PNG или TIFF.');
        return;
    }
    if (file.size > maxUploadBytes) {
        setMessage(`Размер файла превышает лимит ${Math.round(maxUploadBytes / 1024 / 1024)} МБ.`);
        return;
    }
    if (!(await checkAPIHealth())) {
        setMessage('Сервис недоступен. Повторите попытку позже.');
        return;
    }

    setLoading(true);
    try {
        const result = await processImage(file);
        displayResults(result, file);
        await loadHistory();
        setMessage(
            result.cached
                ? 'Результат взят из базы данных: файл с таким именем уже проверялся.'
                : 'Изображение успешно обработано моделью.',
            'success',
        );
    } catch (error) {
        setMessage(error.message || 'Не удалось обработать изображение.');
    } finally {
        setLoading(false);
    }
}

document.addEventListener('DOMContentLoaded', async () => {
    elements.healthStatus = document.getElementById('healthStatus');
    elements.healthStatusText = document.getElementById('healthStatusText');
    elements.uploadBlock = document.getElementById('uploadBlock');
    elements.fileInput = document.getElementById('fileInput');
    elements.selectedFile = document.getElementById('selectedFile');
    elements.answerBlock = document.getElementById('answerBlock');
    elements.answerImage = document.getElementById('answer-img');
    elements.answerText = document.getElementById('answer-text');
    elements.answerAccuracy = document.getElementById('answer-accuracy');
    elements.resultFormat = document.getElementById('resultFormat');
    elements.resultFilename = document.getElementById('resultFilename');
    elements.resultTime = document.getElementById('resultTime');
    elements.resultHistoryId = document.getElementById('resultHistoryId');
    elements.message = document.getElementById('message');
    elements.loadingOverlay = document.getElementById('loadingOverlay');
    elements.historyBody = document.getElementById('historyBody');
    elements.emptyHistory = document.getElementById('emptyHistory');
    elements.sampleList = document.getElementById('sampleList');
    elements.resultExpected = document.getElementById('resultExpected');
    elements.verificationStatus = document.getElementById('verificationStatus');

    elements.uploadBlock.addEventListener('click', () => elements.fileInput.click());
    elements.uploadBlock.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            elements.fileInput.click();
        }
    });
    elements.fileInput.addEventListener('change', (event) => {
        handleFile(event.target.files[0]);
        event.target.value = '';
    });
    elements.uploadBlock.addEventListener('dragover', (event) => {
        event.preventDefault();
        elements.uploadBlock.classList.add('drag-over');
    });
    elements.uploadBlock.addEventListener('dragleave', () => elements.uploadBlock.classList.remove('drag-over'));
    elements.uploadBlock.addEventListener('drop', (event) => {
        event.preventDefault();
        elements.uploadBlock.classList.remove('drag-over');
        handleFile(event.dataTransfer.files[0]);
    });
    document.getElementById('refreshHistory').addEventListener('click', loadHistory);
    await loadSamples();

    await checkAPIHealth();
    await loadHistory();
});
