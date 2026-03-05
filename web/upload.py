"""File upload handling utilities for pandas-mcp-web."""
import os
import uuid
import shutil
from typing import Optional, Tuple
from fastapi import UploadFile, HTTPException
import logging

logger = logging.getLogger(__name__)

# Allowed file extensions
ALLOWED_EXTENSIONS = {'.csv', '.xlsx', '.xls'}

# Maximum file size (100MB)
MAX_FILE_SIZE = 100 * 1024 * 1024


def get_file_extension(filename: str) -> str:
    """Extract file extension from filename."""
    return os.path.splitext(filename)[1].lower()


def validate_uploaded_file(file: UploadFile) -> Tuple[bool, Optional[str]]:
    """
    Validate an uploaded file for type and size.

    Args:
        file: The uploaded file to validate

    Returns:
        Tuple of (is_valid, error_message)
    """
    # Check file extension
    ext = get_file_extension(file.filename)
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"Unsupported file type: {ext}. Allowed types: {', '.join(ALLOWED_EXTENSIONS)}"

    return True, None


def save_uploaded_file(file: UploadFile, upload_dir: str) -> Tuple[str, str]:
    """
    Save an uploaded file with a UUID-based filename.

    Args:
        file: The uploaded file to save
        upload_dir: Directory to save the file in

    Returns:
        Tuple of (file_id, saved_path)
    """
    # Validate file first
    is_valid, error = validate_uploaded_file(file)
    if not is_valid:
        raise HTTPException(status_code=400, detail=error)

    # Generate unique file ID
    file_id = str(uuid.uuid4())
    ext = get_file_extension(file.filename)
    new_filename = f"{file_id}{ext}"

    # Ensure upload directory exists
    os.makedirs(upload_dir, exist_ok=True)

    # Save file
    saved_path = os.path.join(upload_dir, new_filename)

    try:
        # Read file content and check size
        content = file.file.read()
        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=400,
                detail=f"File size exceeds maximum limit of {MAX_FILE_SIZE / (1024*1024):.2f}MB"
            )

        # Write file
        with open(saved_path, 'wb') as f:
            f.write(content)

        logger.info(f"File saved: {saved_path} (size: {len(content) / 1024:.1f}KB)")
        return file_id, saved_path

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to save uploaded file: {e}")
        raise HTTPException(status_code=500, detail="Failed to save uploaded file")


def delete_file(file_path: str) -> bool:
    """
    Delete a file by path.

    Args:
        file_path: Path to the file to delete

    Returns:
        True if deleted successfully
    """
    try:
        if os.path.exists(file_path):
            os.remove(file_path)
            logger.info(f"File deleted: {file_path}")
            return True
        return False
    except Exception as e:
        logger.error(f"Failed to delete file {file_path}: {e}")
        return False


def get_file_size(file_path: str) -> int:
    """Get file size in bytes."""
    if os.path.exists(file_path):
        return os.path.getsize(file_path)
    return 0


def list_uploaded_files(upload_dir: str) -> list:
    """
    List all uploaded files in the upload directory.

    Args:
        upload_dir: Directory containing uploaded files

    Returns:
        List of file info dictionaries
    """
    files = []
    if not os.path.exists(upload_dir):
        return files

    for filename in os.listdir(upload_dir):
        file_path = os.path.join(upload_dir, filename)
        if os.path.isfile(file_path):
            file_id = os.path.splitext(filename)[0]
            ext = os.path.splitext(filename)[1]
            files.append({
                "file_id": file_id,
                "filename": filename,
                "extension": ext,
                "size": os.path.getsize(file_path),
                "size_formatted": f"{os.path.getsize(file_path) / 1024:.1f}KB"
            })

    return files
