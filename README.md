# DrawSite

Application simple pour créer, éditer et parcourir des images dessinées.

## Prérequis
- Python 3.10+
- Un navigateur web

## Backend
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set DATABASE_URL=sqlite:///./drawsite.db
set IMAGE_PATH=./test_images
uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Le backend sera disponible sur http://127.0.0.1:8001

## Frontend
Ouvrez le fichier suivant dans votre navigateur :
```text
frontend/index.html
```

Si vous utilisez un serveur local, vous pouvez aussi lancer :
```bash
cd frontend
python -m http.server 8002
```

Puis ouvrir http://127.0.0.1:8002
