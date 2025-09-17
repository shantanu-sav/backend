"""
Knowledge CRUD API endpoints
"""
import os
import math
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from sqlalchemy.orm import Session
from app.models.database import get_db
from app.core.security import verify_token
from app.api.v1.services.knowledge_service import KnowledgeService
from app.api.v1.schemas.knowledge import (
    KnowledgeItemCreate,
    KnowledgeItemUpdate,
    KnowledgeItemResponse,
    KnowledgeItemListResponse,
    KnowledgeItemFilter,
    FileUploadResponse,
    FileType
)
from app.models.user import User
import math

router = APIRouter(prefix="/knowledge", tags=["Knowledge Management"])


async def get_current_user(
    current_user_data: dict = Depends(verify_token),
    db: Session = Depends(get_db)
) -> User:
    """Convert token verification result to User object"""
    from app.models.user import User
    user = db.query(User).filter(User.id == current_user_data["user_id"]).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def get_knowledge_service(db: Session = Depends(get_db)) -> KnowledgeService:
    """Get knowledge service instance"""
    return KnowledgeService(db)


@router.post("/", response_model=KnowledgeItemResponse)
async def create_knowledge_item(
    item_data: KnowledgeItemCreate,
    current_user: dict = Depends(verify_token),
    db: Session = Depends(get_db),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service)
):
    """Create a new knowledge item without file upload"""
    
    try:
        item = knowledge_service.create_knowledge_item(
            item_data=item_data,
            creator_id=999
        )
        return KnowledgeItemResponse.from_orm(item)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/upload", response_model=FileUploadResponse)
async def upload_knowledge_file(
    file: UploadFile = File(...),
    title: str = Form(...),
    description: Optional[str] = Form(None),
    file_type: FileType = Form(...),
    workspace_id: int = Form(...),
    tags: Optional[str] = Form(None),
    is_public: bool = Form(False),
    store_in_db: Optional[bool] = Form(None),
    current_user: dict = Depends(verify_token),
    db: Session = Depends(get_db),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service)
):
    """Upload a file and create a knowledge item"""
    
    # Validate file
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file selected")
    
    # Parse tags
    tag_list = []
    if tags:
        tag_list = [tag.strip() for tag in tags.split(',') if tag.strip()]
    
    # Create item data
    item_data = KnowledgeItemCreate(
        title=title,
        description=description,
        file_type=file_type,
        file_name=file.filename,
        workspace_id=workspace_id,
        tags=tag_list,
        is_public=is_public
    )
    
    try:
        item = knowledge_service.upload_file(
            file=file,
            item_data=item_data,
            creator_id=999,
            store_in_db=store_in_db
        )
        
        return FileUploadResponse(
            message="File uploaded successfully",
            filename=item.file_name,
            file_size=item.file_size or 0,
            knowledge_item_id=item.id
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/", response_model=KnowledgeItemListResponse)
async def get_knowledge_items(
    workspace_id: Optional[int] = Query(None, description="Filter by workspace ID"),
    file_type: Optional[FileType] = Query(None, description="Filter by file type"),
    tags: Optional[str] = Query(None, description="Filter by tags (comma-separated)"),
    is_public: Optional[bool] = Query(None, description="Filter by public/private status"),
    search: Optional[str] = Query(None, description="Search in title, description, and content"),
    creator_id: Optional[int] = Query(None, description="Filter by creator ID"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: dict = Depends(verify_token),
    db: Session = Depends(get_db),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service)
):
    """Get knowledge items with filtering and pagination"""
    
    # Parse tags
    tag_list = None
    if tags:
        tag_list = [tag.strip() for tag in tags.split(',') if tag.strip()]
    
    # Create filter object
    filters = KnowledgeItemFilter(
        file_type=file_type,
        tags=tag_list,
        is_public=is_public,
        search=search,
        creator_id=creator_id
    )
    
    # Calculate skip value for pagination
    skip = (page - 1) * size
    
    try:
        items, total = knowledge_service.get_knowledge_items(
            user_id=999,
            workspace_id=workspace_id,
            filters=filters,
            skip=skip,
            limit=size
        )
        
        # Calculate total pages
        pages = math.ceil(total / size) if total > 0 else 1
        
        return KnowledgeItemListResponse(
            items=[KnowledgeItemResponse.from_orm(item) for item in items],
            total=total,
            page=page,
            size=size,
            pages=pages
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{item_id}", response_model=KnowledgeItemResponse)
async def get_knowledge_item(
    item_id: int,
    current_user: dict = Depends(verify_token),
    db: Session = Depends(get_db),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service)
):
    """Get a specific knowledge item by ID"""
    
    item = knowledge_service.get_knowledge_item(item_id, 999)
    
    if not item:
        raise HTTPException(status_code=404, detail="Knowledge item not found")
    
    return KnowledgeItemResponse.from_orm(item)


@router.put("/{item_id}", response_model=KnowledgeItemResponse)
async def update_knowledge_item(
    item_id: int,
    item_data: KnowledgeItemUpdate,
    current_user: dict = Depends(verify_token),
    db: Session = Depends(get_db),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service)
):
    """Update a knowledge item"""
    
    item = knowledge_service.update_knowledge_item(item_id, item_data, 999)
    
    if not item:
        raise HTTPException(status_code=404, detail="Knowledge item not found")
    
    return KnowledgeItemResponse.from_orm(item)


@router.delete("/{item_id}")
async def delete_knowledge_item(
    item_id: int,
    current_user: dict = Depends(verify_token),
    db: Session = Depends(get_db),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service)
):
    """Delete a knowledge item"""
    
    success = knowledge_service.delete_knowledge_item(item_id, 999)
    
    if not success:
        raise HTTPException(status_code=404, detail="Knowledge item not found")
    
    return {"message": "Knowledge item deleted successfully"}


@router.get("/{item_id}/download")
async def download_knowledge_file(
    item_id: int,
    current_user: dict = Depends(verify_token),
    db: Session = Depends(get_db),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service)
):
    """Download the file associated with a knowledge item"""
    
    from fastapi.responses import StreamingResponse
    import io
    
    item = knowledge_service.get_knowledge_item(item_id, 999)
    
    if not item:
        raise HTTPException(status_code=404, detail="Knowledge item not found")
    
    # Check if file data is available
    if item.file_data:
        # File stored in database
        file_like = io.BytesIO(item.file_data)
        return StreamingResponse(
            file_like,
            media_type=item.mime_type or "application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename={item.file_name}"}
        )
    elif item.file_path and os.path.exists(item.file_path):
        # File stored in filesystem
        import os
        def iterfile(file_path: str):
            with open(file_path, "rb") as file_like:
                yield from file_like
        
        return StreamingResponse(
            iterfile(item.file_path),
            media_type=item.mime_type or "application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename={item.file_name}"}
        )
    else:
        raise HTTPException(status_code=404, detail="File not found")


@router.get("/workspace/{workspace_id}", response_model=KnowledgeItemListResponse)
async def get_workspace_knowledge_items(
    workspace_id: int,
    file_type: Optional[FileType] = Query(None, description="Filter by file type"),
    tags: Optional[str] = Query(None, description="Filter by tags (comma-separated)"),
    search: Optional[str] = Query(None, description="Search in title, description, and content"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(20, ge=1, le=100, description="Items per page"),
    current_user: dict = Depends(verify_token),
    db: Session = Depends(get_db),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service)
):
    """Get all knowledge items for a specific workspace"""
    
    # Parse tags
    tag_list = None
    if tags:
        tag_list = [tag.strip() for tag in tags.split(',') if tag.strip()]
    
    # Create filter object
    filters = KnowledgeItemFilter(
        file_type=file_type,
        tags=tag_list,
        search=search
    )
    
    # Calculate skip value for pagination
    skip = (page - 1) * size
    
    try:
        items, total = knowledge_service.get_knowledge_items(
            user_id=999,
            workspace_id=workspace_id,
            filters=filters,
            skip=skip,
            limit=size
        )
        
        # Calculate total pages
        pages = math.ceil(total / size) if total > 0 else 1
        
        return KnowledgeItemListResponse(
            items=[KnowledgeItemResponse.from_orm(item) for item in items],
            total=total,
            page=page,
            size=size,
            pages=pages
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
