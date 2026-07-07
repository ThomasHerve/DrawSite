import os
import re
import uuid
import png
import logging
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Optional

from sqlalchemy import create_engine, Column, Integer, String, DateTime, exc
from sqlalchemy.orm import declarative_base, sessionmaker, Session

# Database setup
DATABASE_URL = os.environ.get("DATABASE_URL") or "sqlite:///./drawsite.db"

engine_kwargs = {
    "pool_pre_ping": True,
    "pool_recycle": 3600,
}
if DATABASE_URL.startswith("postgres"):
    engine_kwargs["connect_args"] = {"connect_timeout": 10}
elif DATABASE_URL.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class ImageModel(Base):
    __tablename__ = "images"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, index=True, nullable=False)
    author = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

# Ensure tables are created
Base.metadata.create_all(bind=engine)

app = FastAPI(title="DrawSite API", description="FastAPI backend for DrawSite")

# Configure logging
logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

# CORS Middleware
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Dependency to get DB session
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

class SingleDrawRequest(BaseModel):
    matrix: list[list[list[int]]]
    name: str
    author: str


class BatchDrawRequest(BaseModel):
    images: list[SingleDrawRequest]


class MessageResponse(BaseModel):
    status: str
    message: str
    data: Optional[dict] = None


class ImageData(BaseModel):
    id: int
    name: str
    author: str
    filename: str
    created_at: Optional[str] = None


class ImagesListResponse(BaseModel):
    status: str
    images: list[ImageData]
    skip: int = 0
    limit: int = 100


class EditDrawRequest(BaseModel):
    identifier: str | int  # ID or name of the image to update
    matrix: list[list[list[int]]]
    new_name: Optional[str] = None
    new_author: Optional[str] = None


def get_image_dir() -> str:
    image_path_dir = os.environ.get("IMAGE_PATH")
    if image_path_dir is None:  # Seulement si non défini (pas si vide)
        image_path_dir = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(image_path_dir, exist_ok=True)
    return image_path_dir


def validate_draw_data(name: str, author: str, matrix: list) -> tuple[int, int]:
    if not name:
        raise HTTPException(status_code=400, detail="Name field cannot be empty")
    if not author:
        raise HTTPException(status_code=400, detail="Author field cannot be empty")
    if not re.match(r"^[a-zA-Z0-9_\- ]+$", name):
        raise HTTPException(status_code=400, detail="Name must contain only letters, numbers, spaces, underscores, or hyphens")
    if not isinstance(matrix, list):
        raise HTTPException(status_code=400, detail="Matrix must be a list of rows")
    height = len(matrix)
    if height == 0:
        raise HTTPException(status_code=400, detail="Matrix cannot be empty")
    if not isinstance(matrix[0], list):
        raise HTTPException(status_code=400, detail="Matrix rows must be lists")
    width = len(matrix[0])
    if width == 0:
        raise HTTPException(status_code=400, detail="Matrix rows cannot be empty")
    for r_idx, row in enumerate(matrix):
        if not isinstance(row, list):
            raise HTTPException(status_code=400, detail=f"Row {r_idx} is not a list")
        if len(row) != width:
            raise HTTPException(status_code=400, detail=f"Row {r_idx} has mismatched width (expected {width}, got {len(row)})")
        for c_idx, pixel in enumerate(row):
            if not isinstance(pixel, list):
                raise HTTPException(status_code=400, detail=f"Pixel at row {r_idx}, col {c_idx} is not a list")
            if len(pixel) != 4:
                raise HTTPException(status_code=400, detail=f"Pixel at row {r_idx}, col {c_idx} must have exactly 4 values (RGBA), got {len(pixel)}")
            for ch_idx, val in enumerate(pixel):
                if not isinstance(val, int) or val < 0 or val > 255:
                    raise HTTPException(status_code=400, detail=f"Pixel channel value at row {r_idx}, col {c_idx}, channel {ch_idx} must be an integer between 0 and 255, got {val}")
    return width, height


def find_image_by_identifier(db: Session, identifier: str) -> Optional[ImageModel]:
    try:
        image_id = int(identifier)
    except (TypeError, ValueError):
        image_id = None

    query = db.query(ImageModel)
    if image_id is not None:
        return query.filter((ImageModel.id == image_id) | (ImageModel.name == identifier)).first()
    return query.filter(ImageModel.name == identifier).first()


@app.post("/draw", response_model=MessageResponse)
async def draw(request: SingleDrawRequest, db: Session = Depends(get_db)):
    """
    Crée une nouvelle image à partir d'une matrice RGBA.
    
    - **matrix**: Matrice 3D (hauteur × largeur × [R, G, B, A]) où chaque pixel est une liste de 4 entiers (0-255).
    - **name**: Nom unique de l'image (caractères alphanumériques, underscores, tirets, espaces).
    - **author**: Nom de l'auteur.
    
    Retourne les métadonnées de l'image créée avec son ID.
    
    **Statut HTTP** :
    - 200 : Succès, image créée et sauvegardée.
    - 400 : Erreur de validation (champs vides, matrice invalide, nom existant).
    - 409 : Conflit (nom dupliqué détecté lors de l'insertion).
    - 500 : Erreur serveur (échec de génération PNG ou base de données).
    """
    name = request.name.strip()
    author = request.author.strip()
    matrix = request.matrix
    
    # Validate input data
    width, height = validate_draw_data(name, author, matrix)
    
    # Generate flat rows for pypng
    if not author:
        raise HTTPException(status_code=400, detail="Author field cannot be empty")
        
    # Prevent path traversal and enforce safe name format
    if not re.match(r"^[a-zA-Z0-9_\- ]+$", name):
        raise HTTPException(
            status_code=400, 
            detail="Name must contain only letters, numbers, spaces, underscores, or hyphens"
        )
        
    # Matrix validation
    if not isinstance(matrix, list):
        raise HTTPException(status_code=400, detail="Matrix must be a list of rows")
    
    height = len(matrix)
    if height == 0:
        raise HTTPException(status_code=400, detail="Matrix cannot be empty")
        
    if not isinstance(matrix[0], list):
        raise HTTPException(status_code=400, detail="Matrix rows must be lists")
        
    width = len(matrix[0])
    if width == 0:
        raise HTTPException(status_code=400, detail="Matrix rows cannot be empty")
        
    for r_idx, row in enumerate(matrix):
        if not isinstance(row, list):
            raise HTTPException(status_code=400, detail=f"Row {r_idx} is not a list")
        if len(row) != width:
            raise HTTPException(status_code=400, detail=f"Row {r_idx} has mismatched width (expected {width}, got {len(row)})")
        for c_idx, pixel in enumerate(row):
            if not isinstance(pixel, list):
                raise HTTPException(status_code=400, detail=f"Pixel at row {r_idx}, col {c_idx} is not a list")
            if len(pixel) != 4:
                raise HTTPException(status_code=400, detail=f"Pixel at row {r_idx}, col {c_idx} must have exactly 4 values (RGBA), got {len(pixel)}")
            for ch_idx, val in enumerate(pixel):
                if not isinstance(val, int) or val < 0 or val > 255:
                    raise HTTPException(status_code=400, detail=f"Pixel channel value at row {r_idx}, col {c_idx}, channel {ch_idx} must be an integer between 0 and 255, got {val}")
                    
    # Generate flat rows for pypng: [[R, G, B, A, R, G, B, A, ...], ...]
    flat_rows = []
    for row in matrix:
        flat_row = []
        for pixel in row:
            flat_row.extend(pixel)
        flat_rows.append(flat_row)
        
    # Write image file
    filename = f"{name}.png"
    image_dir = get_image_dir()
    file_path = os.path.join(image_dir, filename)
    
    try:
        w = png.Writer(width=width, height=height, greyscale=False, alpha=True)
        with open(file_path, "wb") as f:
            w.write(f, flat_rows)
    except Exception as e:
        logger.exception("Failed to generate PNG image")
        raise HTTPException(status_code=500, detail="Failed to generate PNG image")
        
    # Save metadata to DB
    try:
        new_image = ImageModel(name=name, author=author, filename=filename)
        db.add(new_image)
        db.commit()
        db.refresh(new_image)
    except exc.IntegrityError:
        # Clean up image on disk if DB insert fails (duplicate name)
        if os.path.exists(file_path):
            os.remove(file_path)
        db.rollback()
        raise HTTPException(
            status_code=409, 
            detail=f"An image with the name '{name}' already exists"
        )
    except Exception as e:
        # Clean up image on disk if DB insert fails
        if os.path.exists(file_path):
            os.remove(file_path)
        logger.exception("Database error during image save")
        raise HTTPException(status_code=500, detail="Database error")
        
    return {
        "status": "success",
        "message": "Image successfully created and saved",
        "data": {
            "id": new_image.id,
            "name": new_image.name,
            "author": new_image.author,
            "filename": new_image.filename
        }
    }

@app.post("/edit-draw", response_model=MessageResponse)
async def edit_draw(request: EditDrawRequest, db: Session = Depends(get_db)):
    """
    Met à jour une image existante avec une nouvelle matrice RGBA.
    
    **Corps de la requête** :
    - **identifier** (str) : ID ou nom de l'image à modifier.
    - **matrix** (list) : Nouvelle matrice RGBA 3D (hauteur × largeur × [R, G, B, A]).
    - **new_name** (str, optionnel) : Nouveau nom pour l'image.
    - **new_author** (str, optionnel) : Nouvel auteur pour l'image.
    
    **Comportement** :
    - Si **new_name** est fourni et différent du nom actuel, vérifie qu'il n'est pas déjà utilisé.
    - Régénère le fichier PNG avec la nouvelle matrice.
    - Si le nom change, l'ancien fichier est supprimé et un nouveau est créé.
    - Met à jour les métadonnées en base de données.
    
    **Statut HTTP** :
    - 200 : Succès, image mise à jour.
    - 400 : Erreur de validation (champs vides, matrice invalide, nom invalide).
    - 404 : Image non trouvée.
    - 409 : Conflit (nouveau nom déjà utilisé).
    - 500 : Erreur serveur.
    """
    identifier = str(request.identifier).strip()
    matrix = request.matrix
    new_name = request.new_name.strip() if request.new_name else None
    new_author = request.new_author.strip() if request.new_author else None
    
    # Find existing image by ID or name
    db_image = find_image_by_identifier(db, identifier)
    
    if not db_image:
        raise HTTPException(
            status_code=404,
            detail=f"Image with identifier '{identifier}' not found"
        )
    
    # Validate new_name if provided
    if new_name:
        if not re.match(r"^[a-zA-Z0-9_\- ]+$", new_name):
            raise HTTPException(
                status_code=400,
                detail="Name must contain only letters, numbers, spaces, underscores, or hyphens"
            )
        # Check if new_name already exists (unless it's the same image)
        existing_with_new_name = db.query(ImageModel).filter(
            ImageModel.name == new_name,
            ImageModel.id != db_image.id
        ).first()
        if existing_with_new_name:
            raise HTTPException(
                status_code=409,
                detail=f"An image with the name '{new_name}' already exists"
            )
    
    # Validate new_author if provided
    if new_author and not new_author.strip():
        raise HTTPException(status_code=400, detail="Author field cannot be empty")
    
    # Matrix validation (same as /draw endpoint)
    if not isinstance(matrix, list):
        raise HTTPException(status_code=400, detail="Matrix must be a list of rows")
    
    height = len(matrix)
    if height == 0:
        raise HTTPException(status_code=400, detail="Matrix cannot be empty")
    
    if not isinstance(matrix[0], list):
        raise HTTPException(status_code=400, detail="Matrix rows must be lists")
    
    width = len(matrix[0])
    if width == 0:
        raise HTTPException(status_code=400, detail="Matrix rows cannot be empty")
    
    for r_idx, row in enumerate(matrix):
        if not isinstance(row, list):
            raise HTTPException(status_code=400, detail=f"Row {r_idx} is not a list")
        if len(row) != width:
            raise HTTPException(status_code=400, detail=f"Row {r_idx} has mismatched width (expected {width}, got {len(row)})")
        for c_idx, pixel in enumerate(row):
            if not isinstance(pixel, list):
                raise HTTPException(status_code=400, detail=f"Pixel at row {r_idx}, col {c_idx} is not a list")
            if len(pixel) != 4:
                raise HTTPException(status_code=400, detail=f"Pixel at row {r_idx}, col {c_idx} must have exactly 4 values (RGBA), got {len(pixel)}")
            for ch_idx, val in enumerate(pixel):
                if not isinstance(val, int) or val < 0 or val > 255:
                    raise HTTPException(status_code=400, detail=f"Pixel channel value at row {r_idx}, col {c_idx}, channel {ch_idx} must be an integer between 0 and 255, got {val}")
    
    # Generate flat rows for pypng
    flat_rows = []
    for row in matrix:
        flat_row = []
        for pixel in row:
            flat_row.extend(pixel)
        flat_rows.append(flat_row)
    
    # Determine new filename and file path
    image_dir = get_image_dir()
    old_file_path = os.path.join(image_dir, db_image.filename)
    
    # Use new name or keep existing one
    final_name = new_name if new_name else db_image.name
    final_author = new_author if new_author else db_image.author
    new_filename = f"{final_name}.png"
    new_file_path = os.path.join(image_dir, new_filename)
    
    # Write new image file
    try:
        w = png.Writer(width=width, height=height, greyscale=False, alpha=True)
        with open(new_file_path, "wb") as f:
            w.write(f, flat_rows)
    except Exception as e:
        logger.exception("Failed to generate PNG image during edit")
        raise HTTPException(status_code=500, detail="Failed to generate PNG image")
    
    # Update database
    try:
        db_image.name = final_name
        db_image.author = final_author
        db_image.filename = new_filename
        db.commit()
        db.refresh(db_image)
        
        # Remove old file if name changed
        if new_name and old_file_path != new_file_path and os.path.exists(old_file_path):
            os.remove(old_file_path)
    except exc.IntegrityError:
        # Clean up new file if DB update fails
        if os.path.exists(new_file_path):
            os.remove(new_file_path)
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"An image with the name '{final_name}' already exists"
        )
    except Exception as e:
        # Clean up new file if DB update fails
        if os.path.exists(new_file_path):
            os.remove(new_file_path)
        logger.exception("Database error during image update")
        raise HTTPException(status_code=500, detail="Database error")
    
    return {
        "status": "success",
        "message": "Image successfully updated",
        "data": {
            "id": db_image.id,
            "name": db_image.name,
            "author": db_image.author,
            "filename": db_image.filename
        }
    }


@app.get("/images", response_model=ImagesListResponse)
async def get_images(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """
    Récupère une liste paginée des métadonnées des images.
    
    **Paramètres de requête** :
    - **skip** (int) : Nombre d'images à ignorer (défaut : 0).
    - **limit** (int) : Nombre maximum d'images à retourner (défaut : 100).
    
    Retourne une liste d'images avec leurs métadonnées (ID, nom, auteur, fichier, date de création).
    
    **Statut HTTP** :
    - 200 : Succès, liste des images retournée.
    - 500 : Erreur serveur (problème avec la base de données).
    """
    try:
        images = db.query(ImageModel).offset(skip).limit(limit).all()
        return {
            "status": "success",
            "images": [
                {
                    "id": img.id,
                    "name": img.name,
                    "author": img.author,
                    "filename": img.filename,
                    "created_at": img.created_at.isoformat() if img.created_at else None
                }
                for img in images
            ],
            "skip": skip,
            "limit": limit,
        }
    except Exception as e:
        logger.exception("Database error during images list retrieval")
        raise HTTPException(status_code=500, detail="Database error")

@app.get("/image/{id}")
async def get_image(id: str, db: Session = Depends(get_db)):
    """
    Récupère une image spécifique par son ID ou son nom.
    
    **Paramètre de chemin** :
    - **id** (str) : Identifiant de l'image (ID numérique ou nom). La recherche est effectuée sur les deux champs.
    
    Retourne le fichier image au format PNG.
    
    **Statut HTTP** :
    - 200 : Succès, image retournée.
    - 404 : Image non trouvée (ID/nom invalide ou fichier manquant sur le disque).
    - 500 : Erreur serveur.
    """
    try:
        # Search by ID or name (handles both numeric and string identifiers)
        db_image = find_image_by_identifier(db, id)
            
        if not db_image:
            raise HTTPException(status_code=404, detail=f"Image with identifier '{id}' not found")
            
        image_dir = get_image_dir()
        file_path = os.path.join(image_dir, db_image.filename)
        
        if not os.path.exists(file_path):
            raise HTTPException(status_code=404, detail="Image file not found on disk")
            
        return FileResponse(file_path, media_type="image/png")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Server error during image retrieval")
        raise HTTPException(status_code=500, detail="Server error")


@app.delete("/image/{id}", response_model=MessageResponse)
async def delete_image(id: str, db: Session = Depends(get_db)):
    """
    Supprime une image par son ID ou son nom.
    
    **Paramètre de chemin** :
    - **id** (str) : Identifiant de l'image (ID numérique ou nom). La recherche est effectuée sur les deux champs.
    
    **Comportement** :
    - Supprime le fichier PNG correspondant du disque.
    - Supprime l'entrée de la base de données.
    
    **Statut HTTP** :
    - 200 : Succès, image supprimée.
    - 404 : Image non trouvée.
    - 500 : Erreur serveur.
    """
    try:
        # Search by ID or name (handles both numeric and string identifiers)
        db_image = find_image_by_identifier(db, id)
        
        if not db_image:
            raise HTTPException(
                status_code=404,
                detail=f"Image with identifier '{id}' not found"
            )
        
        image_dir = get_image_dir()
        file_path = os.path.join(image_dir, db_image.filename)
        
        # Try to delete the file (ignore if file doesn't exist)
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except Exception as e:
            logger.warning(f"Failed to delete image file {file_path}: {str(e)}")
            # Continue with DB deletion even if file deletion fails
        
        # Delete from database
        db.delete(db_image)
        db.commit()
        
        return {
            "status": "success",
            "message": f"Image '{db_image.name}' successfully deleted",
            "data": {
                "id": db_image.id,
                "name": db_image.name,
                "filename": db_image.filename
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Server error during image deletion")
        raise HTTPException(status_code=500, detail="Server error")
