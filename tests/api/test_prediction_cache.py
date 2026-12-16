import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from app import app
import app.database as database
import app.routes as routes


class TestPredictionCache(unittest.TestCase):
    """Проверяет повторное использование результата по имени файла."""

    def test_existing_filename_uses_database_result(self):
        image_buffer = io.BytesIO()
        Image.new('RGB', (32, 32), color='red').save(image_buffer, format='JPEG')
        encoded_image = base64.b64encode(image_buffer.getvalue()).decode('ascii')
        request_data = {
            'image': f'data:image/jpeg;base64,{encoded_image}',
            'filename': 'cache-check-unique.jpg',
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            original_database_path = database.DATABASE_PATH
            database.DATABASE_PATH = Path(temp_dir) / 'predictions.db'
            database.init_db()

            mock_model = Mock()
            mock_model.predict.return_value = np.array([[0.8, 0.2]], dtype=np.float32)
            try:
                with patch.object(routes, 'model', mock_model):
                    first_response = app.test_client().post(
                        '/predict', json=request_data
                    )
                    second_response = app.test_client().post(
                        '/predict', json=request_data
                    )
            finally:
                database.DATABASE_PATH = original_database_path

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        first_data = json.loads(first_response.data)
        second_data = json.loads(second_response.data)

        self.assertFalse(first_data['cached'])
        self.assertTrue(second_data['cached'])
        self.assertEqual(first_data['history_id'], second_data['history_id'])
        self.assertEqual(second_data['predicted_class'], 'Есть дифференцировка')
        mock_model.predict.assert_called_once()


if __name__ == '__main__':
    unittest.main()
