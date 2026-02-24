from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class UploadResponse(BaseModel):
    session_id: str
    images_extracted: int
    images: List[dict]
    extraction_log: List[str]
    pdf_size_bytes: int
    fallback_dpi: int
    image_dpi: int
    dpi_profile: str


class DescribeRequest(BaseModel):
    session_id: str = Field(..., description="Existing chat session identifier")


class DescribeStartResponse(BaseModel):
    session_id: str
    job_id: str
    status: str
    total_images: int
    images_described: int
    description_log: List[str]


class DescriptionUpdate(BaseModel):
    id: str
    description: Optional[str] = None
    judge_score: Optional[int] = None


class DescribeStatusResponse(BaseModel):
    session_id: str
    job_id: str
    status: str
    total_images: int
    images_described: int
    image_descriptions: List[DescriptionUpdate]
    description_log: List[str]
    error: Optional[str] = None
