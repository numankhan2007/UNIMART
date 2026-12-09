from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from typing import List
from dependencies import get_current_user
from models import UserProfile
import cloudinary
import cloudinary.uploader
import os
import logging

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/upload", tags=["Upload"])

# Configure Cloudinary from environment variables
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True
)

# Allowed image types
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5MB


def validate_image(file: UploadFile) -> None:
    """Validate declared image content type before bounded content inspection."""
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file type. Allowed: JPEG, PNG, WEBP, GIF",
        )


async def read_validated_image(file: UploadFile) -> bytes:
    """Read at most MAX_FILE_SIZE + 1 bytes and verify the file signature."""
    validate_image(file)
    contents = await file.read(MAX_FILE_SIZE + 1)
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Image exceeds the 5MB limit.",
        )

    signatures = {
        "image/jpeg": contents.startswith(b"\\xff\\xd8\\xff"),
        "image/png": contents.startswith(b"\\x89PNG\\r\\n\\x1a\\n"),
        "image/webp": len(contents) >= 12 and contents[:4] == b"RIFF" and contents[8:12] == b"WEBP",
        "image/gif": contents.startswith((b"GIF87a", b"GIF89a")),
    }
    if not signatures.get(file.content_type, False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content does not match the declared image type.",
        )
    return contents


@router.post("/image")
async def upload_single_image(
    file: UploadFile = File(...),
    current_user: UserProfile = Depends(get_current_user)
):
    """Upload a single image to Cloudinary. Returns the secure URL."""
    contents = await read_validated_image(file)

    try:
        # Upload to Cloudinary
        result = cloudinary.uploader.upload(
            contents,
            folder="unimart/products",
            resource_type="image",
            transformation=[
                {"width": 800, "height": 800, "crop": "limit"},
                {"quality": "auto:good"},
                {"fetch_format": "auto"}
            ]
        )

        return {
            "url": result["secure_url"],
            "public_id": result["public_id"],
            "width": result.get("width"),
            "height": result.get("height"),
        }
    except Exception:
        logger.exception("Cloudinary image upload failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Image upload provider is temporarily unavailable.",
        )


@router.post("/images")
async def upload_multiple_images(
    files: List[UploadFile] = File(...),
    current_user: UserProfile = Depends(get_current_user)
):
    """Upload multiple images (max 4) to Cloudinary. Returns list of secure URLs."""
    if len(files) > 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum 4 images allowed"
        )

    if len(files) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one image is required"
        )

    uploaded_urls = []

    for file in files:
        contents = await read_validated_image(file)

        try:
            result = cloudinary.uploader.upload(
                contents,
                folder="unimart/products",
                resource_type="image",
                transformation=[
                    {"width": 800, "height": 800, "crop": "limit"},
                    {"quality": "auto:good"},
                    {"fetch_format": "auto"}
                ]
            )
            uploaded_urls.append(result["secure_url"])
        except Exception:
            logger.exception("Cloudinary multi-image upload failed")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="An image upload failed. Please retry the upload.",
            )

    return {"urls": uploaded_urls}
