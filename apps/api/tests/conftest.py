import os
import sys
import tempfile
from pathlib import Path
import pytest

TEMP = tempfile.TemporaryDirectory(prefix='evans-tests-')
os.environ['EVANS_DATA_DIR'] = TEMP.name
os.environ['EVANS_DATABASE_URL'] = 'sqlite:///' + (Path(TEMP.name)/'test.db').as_posix()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from studio.main import app
from studio.db import engine

@pytest.fixture(scope='session')
def client():
    with TestClient(app) as c: yield c
    engine.dispose()
    TEMP.cleanup()

@pytest.fixture
def project(client):
    response = client.post('/api/projects', json={'name':'Test story'})
    assert response.status_code == 201
    return response.json()
