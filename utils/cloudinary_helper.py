import cloudinary
import cloudinary.uploader
from dotenv import load_dotenv
from fastapi import HTTPException, UploadFile
import os

load_dotenv()

cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True,
)


MAX_BYTES = 10 * 1024 * 1024  # 10 MB: sobra para capturas y fotos de celular


async def leer_imagen(file: UploadFile) -> bytes:
    """Valida tipo y tamaño antes de mandar el archivo a Cloudinary."""
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=415, detail="El archivo debe ser una imagen")
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="La imagen supera los 10 MB")
    return content


def upload_image(file_bytes: bytes, folder: str = "facturador") -> str:
    result = cloudinary.uploader.upload(
        file_bytes,
        folder=folder,
        resource_type="image",
    )
    return result["secure_url"]


def delete_image(public_id: str) -> None:
    cloudinary.uploader.destroy(public_id)
